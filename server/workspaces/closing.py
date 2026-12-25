"""Closing a business, and deleting a person's account.

Records are normally kept for good. These are the two exceptions, and
only the people they belong to can ask for them.
"""

from django.db import connection, transaction

from accounts.models import User
from billing.models import Email

from .models import Activity, Invitation, Role, Workspace
from .services import record
from .team import TeamError, end_what_an_owner_made, lock_as_owner

FORMER = "Former member"


@transaction.atomic
def close_workspace(workspace, *, actor):
    """Delete a business and everything in it, for every member."""
    # The strongest lock: billing jobs that would add something wait,
    # and then find the business gone.
    Workspace.objects.select_for_update().filter(pk=workspace.pk).first()
    lock_as_owner(workspace, actor)
    with connection.cursor() as cursor:
        # The database keeps the ledger from being deleted, except in a
        # transaction that asks for it.
        cursor.execute("SET LOCAL tidebill.allow_ledger_delete = 'on'")
    workspace.delete()
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL tidebill.allow_ledger_delete = 'off'")


@transaction.atomic
def delete_account(user):
    """Remove a person and what identifies them in shared records."""
    # Always in the same order, so that two people leaving at once
    # cannot each wait for the other.
    shared = list(
        Workspace.objects.select_for_update(no_key=True, of=("self",))
        .filter(memberships__user=user)
        .order_by("pk")
    )
    user = User.objects.select_for_update().get(pk=user.pk)
    for workspace in shared:
        others = workspace.memberships.exclude(user=user)
        if not others.filter(role=Role.OWNER).exists():
            if workspace.memberships.filter(
                user=user, role=Role.OWNER
            ).exists():
                raise TeamError(
                    f"You are the only owner of {workspace.name}. Close it,"
                    " or make someone else an owner, and then try again."
                )
        end_what_an_owner_made(workspace, user)
        workspace.memberships.filter(user=user).delete()
        record(workspace, user, "workspace.left", workspace)
    _forget(user, shared)
    user.delete()


def _forget(user, workspaces):
    """Take the name and address out of records that others keep."""
    Activity.objects.filter(actor=user).update(actor_name=FORMER)
    Invitation.objects.filter(invited_by=user).update(invited_by_name=FORMER)
    about = Activity.objects.filter(action__regex=r"^(member|invitation)\.")
    about.filter(subject=user.email).update(subject=FORMER)
    for role in Role.values:
        about.filter(subject=f"{user.email} as {role}").update(
            subject=f"{FORMER} as {role}"
        )
        about.filter(
            workspace__in=workspaces, subject=f"{user.name} to {role}"
        ).update(subject=f"{FORMER} to {role}")
    for workspace in workspaces:
        workspace.api_keys.filter(created_by=user).update(
            created_by_name=FORMER
        )
    Invitation.objects.filter(email=user.email).delete()
    Email.objects.filter(workspace=None, to=user.email).delete()
