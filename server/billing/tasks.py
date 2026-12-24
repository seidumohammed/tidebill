"""Scheduled jobs.

The times are in CELERY_BEAT_SCHEDULE.

Celery may run a task twice, or late. Each of these looks in the
database for what still needs doing, so an extra run finds nothing and a
missed run is caught up by the next one.
"""

from celery import shared_task

from . import emails, payments, services


@shared_task
def renew_subscriptions():
    services.renew_due_subscriptions()


@shared_task
def queue_reminders():
    emails.queue_reminders()


@shared_task
def send_emails():
    emails.send_due_emails()


@shared_task
def process_payment_events():
    payments.process_events()


@shared_task
def reconcile_payments():
    payments.reconcile()
