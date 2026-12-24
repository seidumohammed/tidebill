"""Double-entry ledger:

every movement of money is written twice, and the two sides always
cancel out.

Debits are positive and credits are negative, so each entry adds up to
zero. The database refuses an entry that does not, and refuses to change
or delete one. Mistakes are corrected with a new entry.

Revenue is counted when the invoice is issued. Spreading a yearly
payment over twelve months is not done.
"""

from django.db.models import Sum
from django.utils import timezone

from .models import Account, Invoice, LedgerEntry, LedgerPosting


def _post(kind, source, *, invoice, on, lines):
    """`source` is unique, so an event can never be written twice."""
    entry = LedgerEntry.objects.create(
        workspace=invoice.workspace,
        invoice=invoice,
        kind=kind,
        source=source,
        currency=invoice.currency,
        entry_date=on or timezone.localdate(),
    )
    LedgerPosting.objects.bulk_create(
        LedgerPosting(entry=entry, account=account, amount_minor=amount)
        for account, amount in lines
        if amount
    )
    return entry


def invoice_issued(invoice):
    lines = [
        (Account.RECEIVABLE, invoice.total_minor),
        (Account.REVENUE, -invoice.total_minor),
    ]
    _post(
        "invoice_issued",
        f"issued:{invoice.pk}",
        invoice=invoice,
        on=invoice.issued_on,
        lines=lines,
    )


def invoice_voided(invoice):
    lines = [
        (Account.REVENUE, invoice.total_minor),
        (Account.RECEIVABLE, -invoice.total_minor),
    ]
    _post(
        "invoice_voided",
        f"voided:{invoice.pk}",
        invoice=invoice,
        on=None,
        lines=lines,
    )


def payment_received(payment):
    """Record money received.

    An extra payment settles no invoice, so it is owed back to the
    customer.
    """
    amount, fee = payment.amount_minor, payment.fee_minor
    asset = (
        Account.PAYSTACK
        if payment.method == payment.Method.PAYSTACK
        else Account.OUTSIDE
    )
    settles = (
        Account.CUSTOMER_CREDIT if payment.is_extra else Account.RECEIVABLE
    )
    lines = [(asset, amount - fee), (Account.FEES, fee), (settles, -amount)]
    on = timezone.localdate(payment.paid_at)
    _post(
        "payment_received",
        f"payment:{payment.pk}",
        invoice=payment.invoice,
        on=on,
        lines=lines,
    )


def payment_refunded(refund):
    payment = refund.payment
    given_back = (
        Account.CUSTOMER_CREDIT if payment.is_extra else Account.REFUNDS
    )
    lines = [
        (given_back, refund.amount_minor),
        (Account.PAYSTACK, -refund.amount_minor),
    ]
    on = timezone.localdate(refund.finished_at)
    _post(
        "payment_refunded",
        f"refund:{refund.pk}",
        invoice=payment.invoice,
        on=on,
        lines=lines,
    )


def balances(workspace):
    """The balance of each account in each currency.

    Currencies are never added together.
    """
    return (
        LedgerPosting.objects.filter(entry__workspace=workspace)
        .values("entry__currency", "account")
        .annotate(balance_minor=Sum("amount_minor"))
        .order_by("entry__currency", "account")
    )


def problems(workspace):
    """Return every difference between the ledger and the invoices.

    The two are written separately.
    """
    owed = dict(
        workspace.invoices.filter(status=Invoice.Status.OPEN)
        .order_by()
        .values_list("currency")
        .annotate(Sum("total_minor"))
    )
    found, totals, receivable = [], {}, {}
    for row in balances(workspace):
        currency = row["entry__currency"]
        totals[currency] = totals.get(currency, 0) + row["balance_minor"]
        if row["account"] == Account.RECEIVABLE:
            receivable[currency] = row["balance_minor"]
    for currency in sorted({*owed, *totals}):
        if totals.get(currency, 0):
            found.append(
                f"{currency}: debits and credits differ by {totals[currency]}"
            )
        if receivable.get(currency, 0) != owed.get(currency, 0):
            found.append(
                f"{currency}: open invoices add up to {owed.get(currency, 0)},"
                f" but the ledger says {receivable.get(currency, 0)}"
            )
    return found
