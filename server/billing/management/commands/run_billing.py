from django.core.management.base import BaseCommand, CommandError

from billing.services import renew_due_subscriptions


class Command(BaseCommand):
    help = "Renew, bill or end every subscription whose period is over. Safe to run at any time."

    def handle(self, *args, **options):
        renewed, failed = renew_due_subscriptions()
        self.stdout.write(f"Processed {renewed} subscriptions, {failed} failed.")
        if failed:
            raise CommandError("Some subscriptions failed. Details are in the log.")
