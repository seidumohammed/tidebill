from datetime import timedelta

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand

from billing.services import renew_due_subscriptions
from workspaces.demo import build_demo


class Command(BaseCommand):
    help = "Everything a live server needs before it takes visitors. Runs at every start."

    def handle(self, *args, **options):
        call_command("migrate", interactive=False, verbosity=1)
        call_command("clearsessions")
        if settings.DEMO_ENABLED:
            built = build_demo(rebuild_after=timedelta(days=7))
            self.stdout.write("Demo workspace built." if built else "Demo workspace is up to date.")
        # A free server has no scheduler, so billing catches up whenever the server wakes.
        renewed, failed = renew_due_subscriptions()
        self.stdout.write(f"Billing: {renewed} processed, {failed} failed.")
