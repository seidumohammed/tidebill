from django.db import transaction
from django.utils.crypto import get_random_string
from django.utils.text import slugify

from .models import Activity, Membership, Role, Workspace


def record(workspace, actor, action, subject):
    """Call inside the same transaction as the change, so neither is saved without the other."""
    return Activity.objects.create(
        workspace=workspace, actor=actor, action=action, subject=str(subject)[:200]
    )


@transaction.atomic
def create_workspace(*, name, owner):
    # The random ending keeps slugs unique without revealing which business names are taken.
    slug = f"{slugify(name)[:45] or 'workspace'}-{get_random_string(6, 'abcdefghjkmnpqrstuvwxyz23456789')}"
    workspace = Workspace.objects.create(name=name, slug=slug)
    Membership.objects.create(workspace=workspace, user=owner, role=Role.OWNER)
    record(workspace, owner, "workspace.created", name)
    return workspace
