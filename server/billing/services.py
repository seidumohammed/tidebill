"""Every change to a subscription or invoice happens here.

Each function locks the row it changes, so two people (or a person and
the billing job) cannot act on the same record at once. Locks are always
taken in one order, customer, subscription, invoice, payment, refund,
then workspace counter, which rules out deadlocks.
"""

import logging
from datetime import timedelta

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from workspaces.models import Workspace
from workspaces.services import record

from . import ledger
from .dates import next_period_end
from .emails import queue_email
from .formats import format_day
from .models import (
    Customer,
    Email,
    Invoice,
    InvoiceLine,
    Payment,
    Subscription,
)

logger = logging.getLogger(__name__)
PAYMENT_TERMS = timedelta(days=14)
Status = Subscription.Status


class BillingError(Exception):
    """The request is well formed but not allowed right now."""


# Invoices


def _next_invoice_number(workspace_id):
    """Return the next invoice number.

    The update locks the workspace row until the transaction ends, so
    numbers never repeat. If the transaction fails, the count is undone
    with it, so numbers never skip either. A database sequence would be
    faster but leaves gaps.
    """
    Workspace.objects.filter(pk=workspace_id).update(
        last_invoice_number=F("last_invoice_number") + 1
    )
    return Workspace.objects.values_list("last_invoice_number", flat=True).get(
        pk=workspace_id
    )


def _issue_invoice(subscription, *, actor, today):
    start, end, plan = (
        subscription.current_period_start,
        subscription.current_period_end,
        subscription.plan,
    )
    invoice = Invoice.objects.create(
        workspace=subscription.workspace,
        subscription=subscription,
        customer=subscription.customer,
        plan=plan,
        number=_next_invoice_number(subscription.workspace_id),
        customer_name=subscription.customer.name,
        customer_email=subscription.customer.email,
        currency=plan.currency,
        total_minor=plan.amount_minor,
        period_start=start,
        period_end=end,
        issued_on=today,
        due_on=today + PAYMENT_TERMS,
    )
    InvoiceLine.objects.create(
        invoice=invoice,
        description=(
            f"{plan.name}, {format_day(start)} to"
            f" {format_day(end - timedelta(days=1))}"
        ),
        unit_amount_minor=plan.amount_minor,
        amount_minor=plan.amount_minor,
    )
    record(
        subscription.workspace,
        actor,
        "invoice.issued",
        f"{invoice} to {invoice.customer_name}",
    )
    ledger.invoice_issued(invoice)
    queue_email(invoice, Email.Kind.INVOICE, to=invoice.customer_email)
    return invoice


def _close_invoice(invoice, *, actor, status, verb, paid_at=None):
    with transaction.atomic():
        invoice = Invoice.objects.select_for_update(no_key=True).get(
            pk=invoice.pk
        )
        if invoice.status == status:
            return (
                # Already done, so repeating the request is harmless.
                invoice
            )
        if invoice.status != Invoice.Status.OPEN:
            raise BillingError(f"This invoice is already {invoice.status}.")
        invoice.status = status
        invoice.paid_at = (
            paid_at or timezone.now()
            if status == Invoice.Status.PAID
            else None
        )
        invoice.save(update_fields=["status", "paid_at"])
        if status == Invoice.Status.PAID:
            payment = Payment.objects.create(
                workspace=invoice.workspace,
                invoice=invoice,
                method=Payment.Method.MANUAL,
                status=Payment.Status.SUCCEEDED,
                amount_minor=invoice.total_minor,
                currency=invoice.currency,
                paid_at=invoice.paid_at,
            )
            ledger.payment_received(payment)
        else:
            ledger.invoice_voided(invoice)
        record(invoice.workspace, actor, f"invoice.{verb}", invoice)
    return invoice


def mark_invoice_paid(invoice, *, actor, paid_at=None):
    """Record money that arrived another way, such as by bank."""
    return _close_invoice(
        invoice,
        actor=actor,
        status=Invoice.Status.PAID,
        verb="marked_paid",
        paid_at=paid_at,
    )


def void_invoice(invoice, *, actor):
    return _close_invoice(
        invoice, actor=actor, status=Invoice.Status.VOID, verb="voided"
    )


@transaction.atomic
def send_invoice_copy(invoice, *, actor):
    """Email the invoice again, to the customer's current address."""
    invoice = Invoice.objects.select_for_update(no_key=True).get(pk=invoice.pk)
    if invoice.status == Invoice.Status.VOID:
        raise BillingError("This invoice is void, so it cannot be sent.")
    if invoice.emails.filter(status=Email.Status.QUEUED).exists():
        raise BillingError(
            "An email for this invoice is already waiting to be sent."
        )
    email = queue_email(invoice, Email.Kind.COPY, to=invoice.customer.email)
    record(invoice.workspace, actor, "invoice.requested_copy_of", invoice)
    return email


# Subscriptions


def _locked(subscription):
    # "of self" locks the subscription only, not the plan and customer
    # rows joined to it.
    return (
        Subscription.objects.select_for_update(no_key=True, of=("self",))
        .select_related("workspace", "customer", "plan", "scheduled_plan")
        .get(pk=subscription.pk)
    )


@transaction.atomic
def start_subscription(*, customer, plan, actor, today=None):
    today = today or timezone.localdate()
    # Locking the customer stops a second subscription, or an archive,
    # from slipping in halfway.
    customer = Customer.objects.select_for_update(no_key=True).get(
        pk=customer.pk
    )
    # Not locked: that would make everyone joining the same plan queue.
    plan.refresh_from_db()
    if customer.workspace_id != plan.workspace_id:
        raise ValueError(
            "The customer and plan belong to different workspaces."
        )
    if customer.archived_at:
        raise BillingError("This customer is archived. Restore them first.")
    if plan.archived_at:
        raise BillingError(
            "This plan is archived, so it cannot take new customers."
        )
    if customer.subscriptions.exclude(status=Status.CANCELLED).exists():
        raise BillingError(
            "This customer already has a subscription. Change its plan"
            " instead."
        )

    trial_end = today + timedelta(days=plan.trial_days)
    subscription = Subscription.objects.create(
        workspace=customer.workspace,
        customer=customer,
        plan=plan,
        status=Status.TRIALING if plan.trial_days else Status.ACTIVE,
        anchor_day=trial_end.day,
        current_period_start=today,
        current_period_end=(
            trial_end
            if plan.trial_days
            else next_period_end(today, plan.interval, today.day)
        ),
    )
    record(subscription.workspace, actor, "subscription.started", subscription)
    if not plan.trial_days:
        _issue_invoice(subscription, actor=actor, today=today)
    return subscription


@transaction.atomic
def cancel_subscription(subscription, *, actor, immediately=False, today=None):
    """Cancelling never refunds or voids.

    Invoices already issued stay as they are.
    """
    subscription = _locked(subscription)
    if subscription.status == Status.CANCELLED:
        return subscription
    if immediately:
        subscription.status = Status.CANCELLED
        subscription.ended_on = today or timezone.localdate()
        verb = "cancelled"
    elif subscription.cancel_at_period_end:
        return subscription
    else:
        subscription.cancel_at_period_end = True
        verb = "scheduled_cancellation_of"
    subscription.scheduled_plan = None
    subscription.save()
    record(subscription.workspace, actor, f"subscription.{verb}", subscription)
    return subscription


@transaction.atomic
def resume_subscription(subscription, *, actor):
    subscription = _locked(subscription)
    if subscription.status == Status.CANCELLED:
        raise BillingError(
            "This subscription has ended. Start a new one instead."
        )
    if subscription.cancel_at_period_end:
        subscription.cancel_at_period_end = False
        subscription.save()
        record(
            subscription.workspace, actor, "subscription.resumed", subscription
        )
    return subscription


@transaction.atomic
def change_plan(subscription, plan, *, actor):
    """During a trial the plan changes at once.

    After that it changes at renewal, so no part-month sums.
    """
    subscription = _locked(subscription)
    plan.refresh_from_db()
    if subscription.workspace_id != plan.workspace_id:
        raise ValueError(
            "The subscription and plan belong to different workspaces."
        )
    if subscription.status == Status.CANCELLED:
        raise BillingError(
            "This subscription has ended. Start a new one instead."
        )
    if subscription.cancel_at_period_end:
        raise BillingError(
            "This subscription is set to cancel. Keep it before changing the"
            " plan."
        )
    if plan.pk == (subscription.scheduled_plan_id or subscription.plan_id):
        return subscription
    if plan.pk == subscription.plan_id:
        subscription.scheduled_plan = (
            # Choosing the current plan again undoes a scheduled change.
            None
        )
    elif plan.archived_at:
        raise BillingError(
            "This plan is archived, so it cannot take new customers."
        )
    elif plan.currency != subscription.plan.currency:
        raise BillingError(
            f"Choose a plan priced in {subscription.plan.currency}."
        )
    elif subscription.status == Status.TRIALING:
        subscription.plan = plan
    else:
        subscription.scheduled_plan = plan
    subscription.save()
    record(
        subscription.workspace,
        actor,
        "subscription.changed",
        f"{subscription.customer} to {plan}",
    )
    return subscription


# Renewals


def _advance(subscription, today):
    """Move one subscription past the end of its current period:

    either end it or bill the next one.
    """
    boundary = subscription.current_period_end
    if subscription.cancel_at_period_end:
        subscription.status = Status.CANCELLED
        subscription.ended_on = boundary
        subscription.save()
        record(
            subscription.workspace, None, "subscription.ended", subscription
        )
        return
    if subscription.scheduled_plan:
        subscription.plan, subscription.scheduled_plan = (
            subscription.scheduled_plan,
            None,
        )
    subscription.status = Status.ACTIVE
    subscription.current_period_start = boundary
    subscription.current_period_end = next_period_end(
        boundary, subscription.plan.interval, subscription.anchor_day
    )
    subscription.save()
    _issue_invoice(subscription, actor=None, today=today)


@transaction.atomic
def renew_subscription(subscription_id, *, today):
    """Bring one subscription up to date.

    Returns False if there was nothing to do.

    Safe to run twice or in two processes: whoever gets the lock does
    the work, and the other sees that the period has already moved on.
    Missed days are caught up one period at a time.
    """
    subscription = (
        Subscription.objects.select_for_update(
            no_key=True, of=("self",), skip_locked=True
        )
        .select_related("workspace", "customer", "plan", "scheduled_plan")
        .filter(pk=subscription_id)
        .first()
    )
    changed = False
    while (
        subscription
        and subscription.status != Status.CANCELLED
        and subscription.current_period_end <= today
    ):
        _advance(subscription, today)
        changed = True
    return changed


def renew_due_subscriptions(*, today=None):
    """Renew every subscription that is due.

    Each one gets its own transaction, so one failure does not undo or
    block the rest.
    """
    today = today or timezone.localdate()
    due = Subscription.objects.exclude(status=Status.CANCELLED).filter(
        current_period_end__lte=today
    )
    renewed = failed = 0
    for pk in list(
        due.order_by("current_period_end").values_list("pk", flat=True)
    ):
        try:
            renewed += renew_subscription(pk, today=today)
        except Exception:
            logger.exception("Could not renew subscription %s", pk)
            failed += 1
    return renewed, failed
