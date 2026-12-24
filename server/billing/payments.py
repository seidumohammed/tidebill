"""Taking and returning money.

Paystack's webhook and the customer's browser both say "something
happened". Neither is believed: each only makes us ask Paystack
directly, and that answer is what gets saved. So a repeated, late,
missing or out-of-order message cannot do harm.

No database lock is held while waiting for Paystack. Locks follow the
order in billing.services, with payment and then refund after the
invoice.
"""

import logging
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from workspaces.services import record

from . import ledger, paystack
from .models import Invoice, Payment, PaymentEvent, Refund
from .paystack import ProviderRefusedError, ProviderUnavailableError
from .services import BillingError

logger = logging.getLogger(__name__)
REUSE_CHECKOUT = timedelta(minutes=30)
OPENING = timedelta(seconds=30)
GIVE_UP_AFTER = timedelta(days=3)
MAX_EVENT_ATTEMPTS = 20
_signer = signing.Signer(sep=".", salt="billing.pay-invoice")


# The customer's payment link


def pay_url(invoice):
    """An address nobody can guess.

    It works without an account, like a link to a parcel.
    """
    return f"{settings.SITE_URL}/pay/{_signer.sign(invoice.pk.hex)}"


def invoice_from_token(token):
    try:
        return Invoice.objects.select_related("workspace").get(
            pk=_signer.unsign(token)
        )
    except (signing.BadSignature, Invoice.DoesNotExist, ValueError):
        return None


def can_pay_online(invoice):
    return (
        paystack.configured()
        and invoice.status == Invoice.Status.OPEN
        and invoice.currency in paystack.CURRENCIES
        and not invoice.workspace.is_demo
    )


# Paying


def start_checkout(invoice):
    """Return the address of Paystack's page for this invoice."""
    # They may have paid a moment ago, in another tab.
    check_invoice(invoice)
    with transaction.atomic():
        invoice = Invoice.objects.select_for_update(no_key=True).get(
            pk=invoice.pk
        )
        if invoice.status != Invoice.Status.OPEN:
            raise BillingError(f"This invoice is already {invoice.status}.")
        if not can_pay_online(invoice):
            raise BillingError("This invoice cannot be paid online.")
        recent = invoice.payments.filter(
            status=Payment.Status.PENDING,
            created_at__gt=timezone.now() - REUSE_CHECKOUT,
        )
        if payment := recent.exclude(checkout_url="").first():
            return payment.checkout_url
        if recent.filter(created_at__gt=timezone.now() - OPENING).exists():
            # Another click is waiting for Paystack. A second page would
            # make it easy to pay twice.
            raise BillingError(
                "The payment page is already opening. Try again in a few"
                " seconds."
            )
        payment = Payment.objects.create(
            workspace=invoice.workspace,
            invoice=invoice,
            method=Payment.Method.PAYSTACK,
            amount_minor=invoice.total_minor,
            currency=invoice.currency,
        )
    try:
        url = paystack.start_transaction(
            reference=payment.reference,
            email=invoice.customer_email,
            amount_minor=payment.amount_minor,
            currency=payment.currency,
            callback_url=pay_url(invoice),
        )
    except ProviderRefusedError as error:
        logger.error(
            "Paystack refused to start payment %s: %s",
            payment.reference,
            error,
        )
        Payment.objects.filter(pk=payment.pk).update(
            status=Payment.Status.FAILED
        )
        raise BillingError(
            "Online payment is not available for this invoice."
        ) from error
    except ProviderUnavailableError:
        # The customer never got the page, so nobody can pay on it. Let
        # them try again at once.
        Payment.objects.filter(pk=payment.pk).update(
            status=Payment.Status.FAILED
        )
        raise
    Payment.objects.filter(pk=payment.pk).update(checkout_url=url)
    return url


def check_invoice(invoice):
    """Ask Paystack about this invoice's unfinished payments."""
    for payment in invoice.payments.filter(status=Payment.Status.PENDING):
        check_payment(payment)


def check_payment(payment):
    """Ask Paystack what happened, and save it if the money arrived.

    Returns True if it changed anything.
    """
    try:
        answer = paystack.fetch_transaction(payment.reference)
    except ProviderRefusedError:
        # Paystack does not know it: the customer never reached the
        # payment page.
        answer = {}
    if answer.get("status") == "success":
        expected = (
            payment.reference,
            payment.amount_minor,
            payment.currency,
            "test",
        )
        actual = tuple(
            answer.get(key)
            for key in ("reference", "amount", "currency", "domain")
        )
        if actual != expected:
            return _set_aside(
                payment, f"Expected {expected}, but Paystack says {actual}."
            )
        return settle(
            payment,
            fee_minor=answer.get("fees") or 0,
            paid_at=parse_datetime(answer.get("paid_at") or "")
            or timezone.now(),
            provider_id=str(answer.get("id") or ""),
        )
    # "failed" and "abandoned" are not final. The customer can still try
    # again on the same page.
    if payment.created_at < timezone.now() - GIVE_UP_AFTER:
        Payment.objects.filter(
            pk=payment.pk, status=Payment.Status.PENDING
        ).update(status=Payment.Status.FAILED)
    return False


@transaction.atomic
def settle(payment, *, fee_minor, paid_at, provider_id=""):
    """Record money that arrived.

    Whoever gets the lock first does it, and anyone else finds it done.
    """
    invoice = Invoice.objects.select_for_update(no_key=True).get(
        pk=payment.invoice_id
    )
    payment = Payment.objects.select_for_update(no_key=True).get(pk=payment.pk)
    if payment.status == Payment.Status.SUCCEEDED:
        return False
    payment.invoice = invoice
    payment.status, payment.paid_at = Payment.Status.SUCCEEDED, paid_at
    payment.fee_minor, payment.provider_id = fee_minor, provider_id
    # Paid twice, or paid after it was voided. The money is real, so
    # record it as owed to the customer.
    payment.is_extra = invoice.status != Invoice.Status.OPEN
    payment.save()
    if not payment.is_extra:
        invoice.status, invoice.paid_at = Invoice.Status.PAID, paid_at
        invoice.save(update_fields=["status", "paid_at"])
    ledger.payment_received(payment)
    verb = (
        "received_extra_payment_for"
        if payment.is_extra
        else "received_payment_for"
    )
    record(invoice.workspace, None, f"invoice.{verb}", invoice)
    return True


@transaction.atomic
def _set_aside(payment, reason):
    payment = Payment.objects.select_for_update(no_key=True).get(pk=payment.pk)
    if payment.status in (Payment.Status.SUCCEEDED, Payment.Status.REVIEW):
        return False
    logger.error(
        "Payment %s needs a person to look at it. %s",
        payment.reference,
        reason,
    )
    payment.status = Payment.Status.REVIEW
    payment.save(update_fields=["status"])
    record(
        payment.workspace,
        None,
        "invoice.set_aside_payment_for",
        payment.invoice,
    )
    return True


# Refunds


def refund_payment(payment, *, request_id, amount_minor, reason, actor):
    """Save the refund first, then send it.

    If sending fails, a job tries again with the same reference.
    """
    refund = _save_refund(
        payment,
        request_id=request_id,
        amount_minor=amount_minor,
        reason=reason,
        actor=actor,
    )
    try:
        check_refund(refund)
    except ProviderUnavailableError as error:
        logger.warning(
            "Refund %s will be tried again: %s", refund.reference, error
        )
    refund.refresh_from_db()
    return refund


@transaction.atomic
def _save_refund(payment, *, request_id, amount_minor, reason, actor):
    # The lock stops two people from refunding the same money at once.
    waiting = Payment.objects.select_for_update(no_key=True, of=("self",))
    payment = waiting.select_related("workspace", "invoice").get(pk=payment.pk)
    # The browser makes request_id, so a double click or a repeated
    # request finds the first refund.
    if earlier := payment.refunds.filter(request_id=request_id).first():
        if earlier.amount_minor != amount_minor:
            raise BillingError(
                "This refund was already sent with a different amount."
            )
        return earlier
    if payment.method != Payment.Method.PAYSTACK or payment.workspace.is_demo:
        raise BillingError("Only online payments can be refunded here.")
    if payment.status != Payment.Status.SUCCEEDED:
        raise BillingError(
            "This payment has not been received, so there is nothing to"
            " refund."
        )
    if amount_minor > payment.amount_minor - payment.reserved_minor():
        raise BillingError("That is more than what is left to refund.")
    try:
        with transaction.atomic():
            refund = Refund.objects.create(
                payment=payment,
                request_id=request_id,
                amount_minor=amount_minor,
                reason=reason,
            )
    except IntegrityError as error:
        raise BillingError(
            "This refund was already used for another payment."
        ) from error
    record(
        payment.workspace,
        actor,
        "invoice.requested_refund_for",
        payment.invoice,
    )
    return refund


def check_refund(refund):
    """Send a refund, or ask about one that was already sent."""
    payment = refund.payment
    if refund.is_finished:
        return False
    try:
        if refund.provider_id:
            answer = paystack.fetch_refund(refund.provider_id)
        else:
            answer = paystack.create_refund(
                reference=refund.reference,
                transaction=payment.reference,
                amount_minor=refund.amount_minor,
                currency=payment.currency,
                note=refund.reason,
            )
    except ProviderRefusedError as error:
        if refund.provider_id:
            raise ProviderUnavailableError(
                str(error)
            ) from error  # It exists, so "not found" cannot be right.
        return finish_refund(refund, Refund.Status.FAILED, note=str(error))
    status = {
        "processed": Refund.Status.PROCESSED,
        "failed": Refund.Status.FAILED,
        "needs-attention": Refund.Status.ATTENTION,
    }.get(answer.get("status"), Refund.Status.PENDING)
    return finish_refund(
        refund, status, provider_id=str(answer.get("id") or "")
    )


@transaction.atomic
def finish_refund(refund, status, *, provider_id="", note="", at=None):
    """Save the latest news about a refund.

    The ledger changes only when the money has gone back.
    """
    waiting = Refund.objects.select_for_update(no_key=True, of=("self",))
    refund = waiting.select_related("payment__invoice__workspace").get(
        pk=refund.pk
    )
    if refund.is_finished or (
        refund.status == status and refund.provider_id == provider_id
    ):
        return False
    changed = refund.status != status
    refund.status, refund.provider_id = (
        status,
        provider_id or refund.provider_id,
    )
    refund.provider_note = note
    if refund.is_finished:
        refund.finished_at = at or timezone.now()
    refund.save()
    invoice = refund.payment.invoice
    if status == Refund.Status.PROCESSED:
        ledger.payment_refunded(refund)
        record(
            invoice.workspace, None, "invoice.refunded_payment_for", invoice
        )
    elif status == Refund.Status.FAILED:
        record(invoice.workspace, None, "invoice.could_not_refund", invoice)
    elif changed and status == Refund.Status.ATTENTION:
        record(
            invoice.workspace,
            None,
            "invoice.needs_help_with_refund_for",
            invoice,
        )
    return True


# Background jobs


def process_events(*, limit=200):
    """Follow up on webhook messages. Returns (done, not done)."""
    done = failed = 0
    waiting = PaymentEvent.objects.filter(
        processed_at=None, attempts__lt=MAX_EVENT_ATTEMPTS
    )
    for event in list(waiting.order_by("received_at")[:limit]):
        try:
            payment = Payment.objects.filter(reference=event.reference).first()
            if payment and event.name.startswith("refund."):
                for refund in payment.refunds.exclude(
                    status__in=Refund.FINISHED
                ):
                    check_refund(refund)
            elif payment and event.name == "charge.success":
                check_payment(payment)
        except Exception as error:
            level = (
                logging.WARNING
                if isinstance(error, ProviderUnavailableError)
                else logging.ERROR
            )
            logger.log(
                level, "Payment event %s failed", event.pk, exc_info=True
            )
            event.attempts += 1
            event.save(update_fields=["attempts"])
            failed += 1
        else:
            event.processed_at = timezone.now()
            event.save(update_fields=["processed_at"])
            done += 1
    return done, failed


def reconcile(*, limit=200):
    """Ask about everything unfinished, in case a webhook never arrived.

    Returns (changed, failed).
    """
    if not paystack.configured():
        return 0, 0
    changed = failed = 0
    settled_down = timezone.now() - timedelta(minutes=2)
    payments = Payment.objects.filter(
        status=Payment.Status.PENDING, created_at__lt=settled_down
    )
    refunds = Refund.objects.exclude(
        status__in=Refund.FINISHED
    ).select_related("payment")
    work = [
        (check_payment, item)
        for item in payments.order_by("created_at")[:limit]
    ]
    work += [
        (check_refund, item) for item in refunds.order_by("created_at")[:limit]
    ]
    for check, item in work:
        try:
            changed += check(item)
        except Exception as error:
            logger.warning("Could not check %s: %s", item.reference, error)
            failed += 1
    return changed, failed
