from django.core.management.base import BaseCommand, CommandError

from billing.emails import queue_reminders, send_due_emails
from billing.payments import process_events, reconcile
from billing.services import renew_due_subscriptions


class Command(BaseCommand):
    help = (
        "Run every scheduled job once: renewals, payments, reminders, then"
        " email. Safe to run at any time."
    )

    def handle(self, *args, **options):
        renewed, not_renewed = renew_due_subscriptions()
        _, unprocessed = process_events()
        settled, unchecked = reconcile()
        reminded, not_reminded = queue_reminders()
        sent, not_sent = send_due_emails()
        self.stdout.write(
            f"Subscriptions: {renewed} processed, {not_renewed} failed. "
            f"Payments: {settled} updated, {unprocessed + unchecked} failed. "
            f"Reminders: {reminded} queued, {not_reminded} failed. "
            f"Emails: {sent} sent, {not_sent} not sent."
        )
        if not_renewed or unprocessed or unchecked or not_reminded or not_sent:
            raise CommandError("Some jobs failed. Details are in the log.")
