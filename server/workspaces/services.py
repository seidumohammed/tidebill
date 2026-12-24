from django.db import transaction
from django.utils.crypto import get_random_string
from django.utils.text import slugify

from accounts.models import User

from .models import Activity, Membership, Role, Workspace

# Shown when the system made the change, such as a renewal.
AUTOMATIC = "Tidebill"


def record(workspace, actor, action, subject):
    """Write an activity entry.

    Call it inside the same transaction as the change, so neither is
    saved without the other. Pass actor=None for automatic changes. A
    program using an API key has a name but no user.
    """
    return Activity.objects.create(
        workspace=workspace,
        actor=actor if isinstance(actor, User) else None,
        actor_name=actor.name if actor else AUTOMATIC,
        action=action,
        subject=str(subject)[:200],
    )


@transaction.atomic
def create_workspace(*, name, owner):
    # The random ending keeps slugs unique without revealing which
    # business names are taken.
    ending = get_random_string(6, "abcdefghjkmnpqrstuvwxyz23456789")
    slug = f"{slugify(name)[:45] or 'workspace'}-{ending}"
    workspace = Workspace.objects.create(name=name, slug=slug)
    Membership.objects.create(workspace=workspace, user=owner, role=Role.OWNER)
    record(workspace, owner, "workspace.created", name)
    return workspace
