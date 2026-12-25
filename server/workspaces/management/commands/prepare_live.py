from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from billing.emails import forget_old_account_emails


class Command(BaseCommand):
    help = (
        "Everything a live server needs before it takes visitors. Runs at"
        " every start."
    )

    def handle(self, *args, **options):
        call_command("migrate", interactive=False, verbosity=1)
        call_command("clearsessions")
        forget_old_account_emails()
        # A free server has no worker, so the jobs catch up whenever the
        # server wakes.
        try:
            call_command("run_billing")
        except CommandError as error:
            self.stderr.write(
                str(error)
            )  # One failed email must not keep the site offline.
