from datetime import timedelta
from uuid import uuid4

import httpx
import pytest
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient

from billing import emails, ledger, payments, services
from billing.models import Account, Customer, Invoice, Payment, Refund
from billing.paystack import ProviderUnavailableError
from billing.services import BillingError
from workspaces.models import Activity

pytestmark = pytest.mark.django_db


@pytest.fixture
def invoice(acme):
    subscription = services.start_subscription(
        customer=acme.customer, plan=acme.plan, actor=acme.owner
    )
    return subscription.invoices.get()


@pytest.fixture
def paid(invoice, paystack):
    """A payment of 49.00 USD, with a fee of 0.95."""
    payments.start_checkout(invoice)
    payment = invoice.payments.get()
    paystack.customer_pays(payment)
    payments.check_payment(payment)
    payment.refresh_from_db()
    return payment


def balances(workspace):
    return {
        row["account"]: row["balance_minor"]
        for row in ledger.balances(workspace)
    }


def give_back(business, payment, amount, request_id=None):
    return payments.refund_payment(
        payment,
        request_id=request_id or uuid4(),
        amount_minor=amount,
        reason="Asked nicely",
        actor=business.owner,
    )


def customer(invoice, path=""):
    return (
        "/api/pay/" + payments.pay_url(invoice).rsplit("/", 1)[1] + "/" + path
    )


# The customer's page


def test_a_customer_pays_without_an_account(acme, invoice, paystack):
    client = APIClient()
    page = client.get(customer(invoice)).json()
    assert page["can_pay"] is True
    assert page["total_minor"] == 4900
    url = client.post(customer(invoice, "checkout/")).json()["url"]
    payment = invoice.payments.get()
    assert url == f"https://checkout.test/{payment.reference}"

    paystack.customer_pays(payment)
    page = client.post(customer(invoice, "check/")).json()
    assert (page["status"], page["can_pay"]) == ("paid", False)
    assert balances(acme.workspace) == {
        Account.RECEIVABLE: 0,
        Account.REVENUE: -4900,
        Account.PAYSTACK: 4805,
        Account.FEES: 95,
    }
    assert (
        Activity.objects.filter(
            action="invoice.received_payment_for", actor=None
        ).count()
        == 1
    )


def test_the_page_shows_nothing_private(invoice, paystack):
    page = APIClient().get(customer(invoice)).json()
    assert set(page) == {
        "seller",
        "number",
        "customer_name",
        "status",
        "currency",
        "total_minor",
        "due_on",
        "lines",
        "can_pay",
    }


def test_links_cannot_be_guessed_or_changed(acme, invoice, paystack):
    other = Customer.objects.create(
        workspace=acme.workspace, name="Di", email="di@x.test"
    )
    services.start_subscription(
        customer=other, plan=acme.plan, actor=acme.owner
    )
    theirs = Invoice.objects.exclude(pk=invoice.pk).get()
    _, signature = payments.pay_url(invoice).rsplit("/", 1)[1].split(".")
    for token in [
        invoice.pk.hex,
        f"{theirs.pk.hex}.{signature}",
        f"{invoice.pk.hex}.",
        "x",
    ]:
        for method, path in [
            ("get", ""),
            ("post", "checkout/"),
            ("post", "check/"),
        ]:
            assert (
                getattr(APIClient(), method)(
                    f"/api/pay/{token}/{path}"
                ).status_code
                == 404
            )
    assert paystack.calls == []


def test_coming_back_is_not_proof_of_payment(invoice, paystack):
    """Anyone can open the return address.

    Only Paystack's own answer counts.
    """
    payments.start_checkout(invoice)
    page = (
        APIClient()
        .post(customer(invoice, "check/?reference=anything&status=success"))
        .json()
    )
    assert page["status"] == "open"


def test_a_second_click_opens_the_same_checkout(invoice, paystack):
    assert payments.start_checkout(invoice) == payments.start_checkout(invoice)
    assert invoice.payments.count() == 1


@pytest.mark.parametrize("why", ["no key", "demo", "currency", "void"])
def test_invoices_that_cannot_be_paid_online(
    acme, invoice, paystack, settings, why
):
    if why == "no key":
        settings.PAYSTACK_SECRET_KEY = ""
    elif why == "demo":
        invoice.workspace.is_demo = True
        invoice.workspace.save()
    elif why == "currency":
        Invoice.objects.update(currency="EUR")
    else:
        services.void_invoice(invoice, actor=acme.owner)
    assert APIClient().get(customer(invoice)).json()["can_pay"] is False
    assert APIClient().post(customer(invoice, "checkout/")).status_code == 409
    assert paystack.calls == []


def test_the_email_has_the_link_only_when_it_works(
    invoice, paystack, settings
):
    emails.send_due_emails()
    assert payments.pay_url(invoice) in mail.outbox[0].body
    settings.PAYSTACK_SECRET_KEY = ""
    assert "/pay/" not in emails._message(invoice.emails.get()).body


# Things that go wrong


@pytest.mark.parametrize(
    "failure",
    [httpx.ConnectError("Down"), httpx.ReadTimeout("Slow"), 500, 401, 429],
)
def test_an_outage_decides_nothing(invoice, paystack, failure):
    payments.start_checkout(invoice)
    payment = invoice.payments.get()
    paystack.customer_pays(payment)
    paystack.broken = failure
    with pytest.raises(ProviderUnavailableError):
        payments.check_payment(payment)
    assert (
        APIClient().post(customer(invoice, "check/")).json()["status"]
        == "open"
    )
    Payment.objects.update(created_at=timezone.now() - timedelta(minutes=5))
    assert payments.reconcile() == (0, 1)
    paystack.broken = None
    assert payments.reconcile() == (1, 0)
    invoice.refresh_from_db()
    assert invoice.status == "paid"


def test_an_outage_at_checkout_is_explained(invoice, paystack):
    paystack.broken = httpx.ConnectError("Down")
    answer = APIClient().post(customer(invoice, "checkout/"))
    assert answer.status_code == 409
    assert "Try again" in answer.json()["detail"]
    paystack.broken = None
    assert APIClient().post(customer(invoice, "checkout/")).status_code == 200


@pytest.mark.parametrize(
    "wrong",
    [
        {"amount": 49},
        {"currency": "NGN"},
        {"domain": "live"},
        {"reference": "another"},
    ],
)
def test_a_payment_that_does_not_match_is_set_aside(
    acme, invoice, paystack, wrong
):
    payments.start_checkout(invoice)
    payment = invoice.payments.get()
    paystack.customer_pays(payment, **wrong)
    payments.check_payment(payment)
    payment.refresh_from_db()
    invoice.refresh_from_db()
    assert (payment.status, invoice.status) == ("review", "open")
    assert Account.PAYSTACK not in balances(acme.workspace)


def test_a_checkout_nobody_finished_is_closed_after_three_days(
    invoice, paystack
):
    payments.start_checkout(invoice)
    Payment.objects.update(created_at=timezone.now() - timedelta(days=2))
    payments.reconcile()
    assert invoice.payments.get().status == "pending"
    Payment.objects.update(created_at=timezone.now() - timedelta(days=4))
    payments.reconcile()
    assert invoice.payments.get().status == "failed"


@pytest.mark.parametrize(
    "close", [services.mark_invoice_paid, services.void_invoice]
)
def test_money_for_a_closed_invoice_is_owed_back(
    acme, invoice, paystack, close
):
    payments.start_checkout(invoice)
    payment = invoice.payments.get()
    close(invoice, actor=acme.owner)
    paystack.customer_pays(payment)
    payments.check_payment(payment)
    payment.refresh_from_db()
    assert payment.is_extra
    assert balances(acme.workspace)[Account.CUSTOMER_CREDIT] == -4900
    assert ledger.problems(acme.workspace) == []

    refund = give_back(acme, payment, 4900)
    paystack.finish_refund(refund)
    payments.reconcile()
    now = balances(acme.workspace)
    assert now[Account.CUSTOMER_CREDIT] == 0
    assert (
        Account.REFUNDS not in now
    )  # It was never income, so it is not a refund of income.


# Refunds


def test_part_of_a_payment_is_refunded(acme, paid, paystack):
    refund = give_back(acme, paid, 1500)
    assert refund.status == "pending"
    assert Account.REFUNDS not in balances(
        acme.workspace
    )  # Not until the money has gone.
    paystack.finish_refund(refund)
    assert payments.reconcile() == (1, 0)
    assert payments.reconcile() == (0, 0)
    now = balances(acme.workspace)
    assert (now[Account.REFUNDS], now[Account.PAYSTACK]) == (1500, 3305)
    seen = acme.owner_client.get(
        acme.url(f"invoices/{paid.invoice_id}/")
    ).json()
    assert seen["refunded_minor"] == 1500
    assert seen["payments"][0]["refundable_minor"] == 3400


def test_no_more_can_be_refunded_than_was_paid(acme, paid):
    give_back(acme, paid, 3000)
    with pytest.raises(BillingError, match="more than what is left"):
        give_back(acme, paid, 1901)
    give_back(acme, paid, 1900)
    with pytest.raises(BillingError, match="more than what is left"):
        give_back(acme, paid, 1)


def test_a_repeated_request_refunds_once(acme, paid, paystack):
    request_id = uuid4()
    first = give_back(acme, paid, 1000, request_id)
    assert give_back(acme, paid, 1000, request_id) == first
    assert len(paystack.refunds) == 1
    with pytest.raises(BillingError, match="different amount"):
        give_back(acme, paid, 2000, request_id)


def test_a_lost_answer_does_not_refund_twice(acme, paid, paystack):
    """The worst case:

    Paystack made the refund, but we never heard back.
    """
    paystack.lose_answers = True
    refund = give_back(acme, paid, 1000)
    assert (refund.status, refund.provider_id) == ("pending", "")
    paystack.lose_answers = False
    paystack.finish_refund(refund)
    payments.reconcile()
    refund.refresh_from_db()
    assert refund.status == "processed"
    assert len(paystack.refunds) == 1


def test_a_failed_refund_can_be_tried_again(acme, paid, paystack):
    refund = give_back(acme, paid, 4900)
    paystack.finish_refund(refund, "failed")
    payments.reconcile()
    assert Account.REFUNDS not in balances(acme.workspace)
    assert give_back(acme, paid, 4900).status == "pending"


def test_a_stuck_refund_is_reported_once(acme, paid, paystack):
    refund = give_back(acme, paid, 100)
    paystack.finish_refund(refund, "needs-attention")
    payments.reconcile()
    payments.reconcile()
    refund.refresh_from_db()
    assert refund.status == "attention"
    assert (
        Activity.objects.filter(
            action="invoice.needs_help_with_refund_for"
        ).count()
        == 1
    )


def test_a_payment_recorded_by_hand_is_not_refunded_here(
    acme, invoice, paystack
):
    services.mark_invoice_paid(invoice, actor=acme.owner)
    with pytest.raises(BillingError, match="Only online payments"):
        give_back(acme, invoice.payments.get(), 100)
    assert paystack.calls == []


def test_who_may_refund(acme, rival, paid):
    path = f"invoices/{paid.invoice_id}/refund/"
    body = {
        "payment": str(paid.pk),
        "request_id": str(uuid4()),
        "amount_minor": 100,
        "reason": "Late",
    }
    assert (
        APIClient().post(acme.url(path), body, format="json").status_code
        == 401
    )
    assert (
        acme.viewer_client.post(
            acme.url(path), body, format="json"
        ).status_code
        == 403
    )
    assert (
        rival.owner_client.post(
            acme.url(path), body, format="json"
        ).status_code
        == 404
    )
    assert (
        rival.owner_client.post(
            rival.url(path), body, format="json"
        ).status_code
        == 404
    )

    # Their own invoice, with somebody else's payment.
    theirs = services.start_subscription(
        customer=rival.customer, plan=rival.plan, actor=rival.owner
    )
    mixed = rival.url(f"invoices/{theirs.invoices.get().pk}/refund/")
    assert (
        rival.owner_client.post(mixed, body, format="json").status_code == 404
    )
    assert Refund.objects.count() == 0
    assert (
        acme.manager_client.post(
            acme.url(path), body, format="json"
        ).status_code
        == 200
    )


@pytest.mark.parametrize("amount", [0, -100, 1.5, "all", None])
def test_refund_amounts_are_checked(acme, paid, amount):
    body = {
        "payment": str(paid.pk),
        "request_id": str(uuid4()),
        "amount_minor": amount,
        "reason": "Late",
    }
    answer = acme.owner_client.post(
        acme.url(f"invoices/{paid.invoice_id}/refund/"), body, format="json"
    )
    assert answer.status_code == 400
    assert Refund.objects.count() == 0


def test_listing_payments_and_refunds_uses_a_fixed_number_of_queries(
    acme, paystack, django_assert_max_num_queries
):
    for number in range(4):
        payer = Customer.objects.create(
            workspace=acme.workspace, name="P", email=f"p{number}@x.test"
        )
        bill = services.start_subscription(
            customer=payer, plan=acme.plan, actor=acme.owner
        ).invoices.get()
        payments.start_checkout(bill)
        paystack.customer_pays(bill.payments.get())
        payments.check_invoice(bill)
        give_back(acme, bill.payments.get(), 100)
    with django_assert_max_num_queries(9):
        assert (
            len(acme.owner_client.get(acme.url("invoices/")).json()["results"])
            == 4
        )
