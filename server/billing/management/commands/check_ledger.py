from django.core.management.base import BaseCommand, CommandError

from billing.ledger import problems
from workspaces.models import Workspace


class Command(BaseCommand):
    help = (
        "Compare every workspace's ledger with its invoices. Fails if anything"
        " does not match."
    )

    def handle(self, *args, **options):
        checked = found = 0
        for workspace in Workspace.objects.order_by("slug").iterator():
            checked += 1
            for problem in problems(workspace):
                found += 1
                self.stderr.write(f"{workspace.slug}: {problem}")
        self.stdout.write(
            f"Checked {checked} workspaces, found {found} problems."
        )
        if found:
            raise CommandError("The ledger does not match the invoices.")
