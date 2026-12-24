from importlib import import_module

import pytest
from django.apps import apps
from django.core.management import CommandError, call_command
from django.db import IntegrityError, connection, transaction

from billing import ledger, services
from billing.models import (
    Account,
    Invoice,
    LedgerEntry,
    LedgerPosting,
    Payment,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def invoice(acme):
    subscription = services.start_subscription(
        customer=acme.customer, plan=acme.plan, actor=acme.owner
    )
    return subscription.invoices.get()


def postings(invoice):
    rows = LedgerPosting.objects.filter(entry__invoice=invoice).order_by("id")
    return list(rows.values_list("entry__kind", "account", "amount_minor"))


def test_issuing_and_voiding_cancel_out(acme, invoice):
    services.void_invoice(invoice, actor=acme.owner)
    assert postings(invoice) == [
        ("invoice_issued", Account.RECEIVABLE, 4900),
        ("invoice_issued", Account.REVENUE, -4900),
        ("invoice_voided", Account.REVENUE, 4900),
        ("invoice_voided", Account.RECEIVABLE, -4900),
    ]
    assert ledger.problems(acme.workspace) == []


def test_paying_by_hand_moves_the_debt(acme, invoice):
    services.mark_invoice_paid(invoice, actor=acme.owner)
    assert postings(invoice)[2:] == [
        ("payment_received", Account.OUTSIDE, 4900),
        ("payment_received", Account.RECEIVABLE, -4900),
    ]


def test_the_database_refuses_an_entry_that_does_not_balance(invoice):
    entry = LedgerEntry.objects.get()
    with (
        pytest.raises(IntegrityError, match="does not balance"),
        transaction.atomic(),
    ):
        LedgerPosting.objects.create(
            entry=entry, account=Account.REVENUE, amount_minor=-1
        )
        # What happens when a real transaction ends.
        connection.check_constraints()


def test_the_database_refuses_changes(invoice):
    for change in [
        lambda: LedgerPosting.objects.update(amount_minor=1),
        lambda: LedgerPosting.objects.all().delete(),
        lambda: LedgerEntry.objects.update(currency="GHS"),
        lambda: invoice.workspace.delete(),
    ]:
        with (
            pytest.raises(IntegrityError, match="cannot be changed"),
            transaction.atomic(),
        ):
            change()
    assert len(postings(invoice)) == 2


def test_the_same_event_cannot_be_written_twice(invoice):
    with pytest.raises(IntegrityError), transaction.atomic():
        ledger.invoice_issued(invoice)


def test_a_mismatch_is_found(acme, invoice, capsys):
    call_command("check_ledger")
    Invoice.objects.update(
        status="void"
    )  # Someone changes the database directly.
    assert ledger.problems(acme.workspace) == [
        "USD: open invoices add up to 0, but the ledger says 4900"
    ]
    with pytest.raises(CommandError):
        call_command("check_ledger")
    assert "USD: open invoices" in capsys.readouterr().err


def test_currencies_are_kept_apart(acme, invoice):
    acme.plan.pk, acme.plan.currency, acme.plan.name = None, "GHS", "Cedi"
    acme.plan.save()
    acme.customer.pk = None
    acme.customer.email = "other@x.test"
    acme.customer.save()
    services.start_subscription(
        customer=acme.customer, plan=acme.plan, actor=acme.owner
    )
    rows = acme.viewer_client.get(acme.url("ledger/balances/")).json()
    assert [
        (row["currency"], row["account"], row["balance_minor"]) for row in rows
    ] == [
        ("GHS", "receivable", 4900),
        ("GHS", "revenue", -4900),
        ("USD", "receivable", 4900),
        ("USD", "revenue", -4900),
    ]


def test_the_ledger_is_private_and_read_only(acme, rival, invoice):
    assert (
        acme.viewer_client.get(acme.url("ledger/")).json()["results"][0][
            "invoice"
        ]
        == "INV-00001"
    )
    assert rival.owner_client.get(rival.url("ledger/")).json()["results"] == []
    assert rival.owner_client.get(rival.url("ledger/balances/")).json() == []
    assert rival.owner_client.get(acme.url("ledger/")).status_code == 404
    for method in ["post", "put", "patch", "delete"]:
        assert (
            getattr(acme.owner_client, method)(acme.url("ledger/")).status_code
            == 405
        )


@pytest.mark.parametrize(
    "close", [None, services.mark_invoice_paid, services.void_invoice]
)
def test_older_invoices_get_the_same_entries(acme, invoice, close):
    """The migration must agree with the code for new entries."""
    if close:
        close(invoice, actor=acme.owner)
    expected = postings(invoice)
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL tidebill.allow_ledger_delete = 'on'")
    LedgerEntry.objects.all().delete()
    Payment.objects.all().delete()
    import_module("billing.migrations.0006_ledger_history").write_history(
        apps, None
    )
    assert postings(invoice) == expected
    assert ledger.problems(acme.workspace) == []
