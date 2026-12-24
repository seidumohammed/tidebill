"""Who can use a workspace:

members, invitations and API keys. Only owners change these.

Every change locks the workspace row first and then checks that the
person is still an owner. Two owners who remove each other at the same
moment therefore take turns, and one of them is left.
"""

import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from billing.emails import queue_invitation

from .demo import PEOPLE
from .models import ApiKey, Invitation, Membership, Role, Workspace
from .services import record

INVITATION_LASTS = timedelta(days=7)
MAX_KEYS = 20
KEY_START = "tbk_"
_signer = signing.Signer(sep=".", salt="workspaces.invitation")


class TeamError(Exception):
    """The request is well formed but not allowed right now."""


def _lock_as_owner(workspace, actor):
    Workspace.objects.select_for_update(no_key=True).get(pk=workspace.pk)
    if not workspace.memberships.filter(user=actor, role=Role.OWNER).exists():
        raise TeamError("You are no longer an owner of this workspace.")


# Members


@transaction.atomic
def change_role(membership, role, *, actor):
    _lock_as_owner(membership.workspace, actor)
    membership = (
        Membership.objects.select_related("workspace", "user")
        .filter(pk=membership.pk)
        .first()
    )
    if membership is None:
        raise TeamError("This person has just been removed.")
    if membership.role == role:
        return membership
    _lose_ownership(membership)
    membership.role = role
    membership.save(update_fields=["role"])
    record(
        membership.workspace,
        actor,
        "member.changed",
        f"{membership.user.name} to {role}",
    )
    return membership


@transaction.atomic
def remove_member(membership, *, actor):
    _lock_as_owner(membership.workspace, actor)
    membership = (
        Membership.objects.select_related("workspace", "user")
        .filter(pk=membership.pk)
        .first()
    )
    if membership is None:
        return  # Somebody else removed them a moment ago.
    _lose_ownership(membership)
    membership.delete()
    record(membership.workspace, actor, "member.removed", membership.user.name)


def _lose_ownership(membership):
    """Without this, someone could keep a way back in:

    a key, or an invitation to a second address.
    """
    if membership.role != Role.OWNER:
        return
    workspace, user = membership.workspace, membership.user
    if (
        not workspace.memberships.filter(role=Role.OWNER)
        .exclude(pk=membership.pk)
        .exists()
    ):
        raise TeamError(
            "A workspace needs at least one owner. Make someone else an owner"
            " first."
        )
    now = timezone.now()
    workspace.api_keys.filter(created_by=user, revoked_at=None).update(
        revoked_at=now
    )
    workspace.invitations.filter(
        invited_by=user, accepted_at=None, revoked_at=None
    ).update(revoked_at=now)


# Invitations


def invitation_url(invitation):
    return f"{settings.SITE_URL}/invite/{_signer.sign(str(invitation.pk))}"


def invitation_from_token(token):
    """The invitation, if it can still be used."""
    try:
        pk = int(_signer.unsign(token))
    except (signing.BadSignature, ValueError):
        return None
    invitation = (
        Invitation.objects.select_related("workspace").filter(pk=pk).first()
    )
    return invitation if invitation and invitation.is_open else None


def _is_demo_account(email):
    """Say whether an address belongs to the public demo.

    The demo closes if its visitor can reach a second workspace, so
    nobody may invite them.
    """
    return email in {address for address, _, _ in PEOPLE}


@transaction.atomic
def invite(workspace, *, email, role, actor):
    email = email.strip().lower()
    _lock_as_owner(workspace, actor)
    if _is_demo_account(email):
        raise TeamError(
            "This address belongs to the demo and cannot be invited."
        )
    if workspace.memberships.filter(user__email=email).exists():
        raise TeamError("This person is already in the workspace.")
    earlier = workspace.invitations.filter(
        email=email, accepted_at=None, revoked_at=None
    ).first()
    if earlier and earlier.is_open:
        raise TeamError(
            "This person already has an invitation. Withdraw it to send a new"
            " one."
        )
    if earlier:  # It ran out, so a new one takes its place.
        earlier.revoked_at = timezone.now()
        earlier.save(update_fields=["revoked_at"])
    invitation = Invitation.objects.create(
        workspace=workspace,
        email=email,
        role=role,
        invited_by=actor,
        invited_by_name=actor.name,
        expires_at=timezone.now() + INVITATION_LASTS,
    )
    queue_invitation(invitation)
    record(workspace, actor, "member.invited", invitation)
    return invitation


@transaction.atomic
def withdraw_invitation(invitation, *, actor):
    _lock_as_owner(invitation.workspace, actor)
    invitation = Invitation.objects.select_for_update(no_key=True).get(
        pk=invitation.pk
    )
    if invitation.accepted_at:
        raise TeamError(
            "This invitation was already accepted. Remove the person instead."
        )
    if not invitation.revoked_at:
        invitation.revoked_at = timezone.now()
        invitation.save(update_fields=["revoked_at"])
        record(invitation.workspace, actor, "invitation.withdrew", invitation)
    return invitation


@transaction.atomic
def accept_invitation(invitation, *, user=None, name="", password=""):
    """Join as `user`, or as a new account made here.

    The lock means a link can only be used once.
    """
    invitation = Invitation.objects.select_for_update(no_key=True).get(
        pk=invitation.pk
    )
    if not invitation.is_open:
        raise TeamError(
            "This invitation is no longer valid. Ask for a new one."
        )
    if user is None:
        user = User.objects.create_user(invitation.email, password, name=name)
    elif user.email != invitation.email:
        raise TeamError(
            f"This invitation is for {invitation.email}. Sign out, then open"
            " the link again."
        )
    if _is_demo_account(user.email):
        raise TeamError("The demo account cannot join a workspace.")
    invitation.accepted_at = timezone.now()
    invitation.save(update_fields=["accepted_at"])
    _, joined = Membership.objects.get_or_create(
        workspace=invitation.workspace,
        user=user,
        defaults={"role": invitation.role},
    )
    if joined:
        record(
            invitation.workspace,
            user,
            "workspace.joined",
            f"as {invitation.role}",
        )
    return user


# API keys


def hash_key(key):
    """A plain hash is enough:

    keys are long and random, so unlike passwords they cannot be
    guessed.
    """
    return hashlib.sha256(key.encode()).hexdigest()


@transaction.atomic
def create_api_key(workspace, *, name, can_write, actor):
    """Return the record and the key itself.

    The key is never shown again.
    """
    _lock_as_owner(workspace, actor)
    if workspace.api_keys.filter(revoked_at=None).count() >= MAX_KEYS:
        raise TeamError(
            f"A workspace can have {MAX_KEYS} keys. Revoke one first."
        )
    key = KEY_START + secrets.token_urlsafe(32)
    saved = ApiKey.objects.create(
        workspace=workspace,
        name=name,
        prefix=key[:12],
        key_hash=hash_key(key),
        can_write=can_write,
        created_by=actor,
        created_by_name=actor.name,
    )
    record(workspace, actor, "api_key.created", name)
    return saved, key


@transaction.atomic
def revoke_api_key(api_key, *, actor):
    _lock_as_owner(api_key.workspace, actor)
    api_key.refresh_from_db()
    if not api_key.revoked_at:
        api_key.revoked_at = timezone.now()
        api_key.save(update_fields=["revoked_at"])
        record(api_key.workspace, actor, "api_key.revoked", api_key)
    return api_key
