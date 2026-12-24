from datetime import timedelta

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from workspaces.demo import build_demo


class Command(BaseCommand):
    help = (
        "Everything a live server needs before it takes visitors. Runs at"
        " every start."
    )

    def handle(self, *args, **options):
        call_command("migrate", interactive=False, verbosity=1)
        call_command("clearsessions")
        if settings.DEMO_ENABLED:
            built = build_demo(rebuild_after=timedelta(days=7))
            self.stdout.write(
                "Demo workspace built."
                if built
                else "Demo workspace is up to date."
            )
        # A free server has no worker, so the jobs catch up whenever the
        # server wakes.
        try:
            call_command("run_billing")
        except CommandError as error:
            self.stderr.write(
                str(error)
            )  # One failed email must not keep the site offline.
