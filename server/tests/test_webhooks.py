import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from django.test import Client

from billing import payments, paystack, services
from billing.models import PaymentEvent

from .fake_paystack import signed

URL = "/api/webhooks/paystack/"

# Published by Paystack in the tests of its WooCommerce plugin, so these
# do not depend on our own code.
BODY = (
    b'{"event":"charge.success","data":{"reference":"123_1730000000",'
    b'"amount":500000,"currency":"NGN","domain":"test"}}'
)
SENT_AT = 1793894400
SECRET_A, SECRET_B = "whsec_" + "a" * 64, "whsec_" + "b" * 64
HEX_A = (
    "6e77742cdfba46b095cd0abab9b2b6531c7729010a1a6312cc155850aaa790a6"
    "e0bfc11c4d6139539639606184c5f0e4fc2df4296c5f2d8afa0ec375bbb616de"
)
HEX_B = (
    "0df9a5a38ecd42e03c8ddbe18314fc4075117a1e7901870a46adf0275cd901b3"
    "58989be7e2eca3809d5aaeda8f655084da2f9f9d6d4dc83ff84a1e78758e63e4"
)
OLD_KEY = "sk_test_" + "c" * 40
OLD_HEX = (
    "63dabf32a3e7dcaa497075bc5cf0fe5e39aa2b844c01972c533670b1880c5a1f"
    "11fa508f9c6d4e27a54e961a53e1943a19c84c89545533440acad09898fb23d8"
)
ONE = f"t={SENT_AT},v1=whk_0a1b2c3d:{HEX_A}"
BOTH = f"{ONE},v1=whk_9f8e7d6c:{HEX_B}"


@pytest.fixture
def keys(settings):
    settings.PAYSTACK_SECRET_KEY = OLD_KEY
    settings.PAYSTACK_WEBHOOK_SECRET = SECRET_A
    return settings


def valid(header, *, body=BODY, now=SENT_AT, name="Paystack-Signature"):
    return paystack.signature_is_valid(body, {name: header}, now=now)


def test_paystacks_own_examples_are_accepted(keys):
    assert valid(ONE)
    assert valid(ONE, now=SENT_AT + 300)
    keys.PAYSTACK_WEBHOOK_SECRET = SECRET_B
    # While secrets are being replaced, there is one signature for each.
    assert valid(BOTH)
    keys.PAYSTACK_WEBHOOK_SECRET = ""
    assert valid(OLD_HEX, name="X-Paystack-Signature")


def test_forged_changed_and_old_messages_are_refused(keys):
    assert not valid(ONE, body=BODY.replace(b"500000", b"500"))
    assert not valid(ONE, now=SENT_AT + 301)
    assert not valid(ONE, now=SENT_AT - 301)
    assert not valid(ONE.replace(str(SENT_AT), str(SENT_AT + 1)))
    assert not valid(f"t={SENT_AT + 1},{ONE}")
    for header in [
        "",
        "garbage",
        f"t={SENT_AT}",
        f"v1=whk:{HEX_A}",
        f"t=abc,v1=whk:{HEX_A}",
        "é",
        OLD_HEX,
    ]:
        assert not valid(header)
    # Once the new secret is set, the API key alone cannot sign
    # messages.
    assert not valid(OLD_HEX, name="X-Paystack-Signature")
    keys.PAYSTACK_WEBHOOK_SECRET = SECRET_B
    assert not valid(ONE)


def post(body, headers):
    # This client insists on CSRF tokens like a real browser session, so
    # it shows none is needed here.
    client = Client(enforce_csrf_checks=True)
    return client.post(
        URL, body, content_type="application/json", headers=headers
    ).status_code


@pytest.mark.django_db
def test_only_signed_messages_are_kept(paystack):
    body, headers = signed("charge.success", {"reference": "tb-1"})
    assert post(body, {}) == 401
    assert post(body + b" ", headers) == 401
    assert (
        post(
            *signed(
                "charge.success", {"reference": "tb-1"}, key="sk_test_wrong"
            )
        )
        == 401
    )
    assert PaymentEvent.objects.count() == 0
    assert post(body, headers) == 200


@pytest.mark.django_db
def test_a_repeated_message_is_kept_once_and_without_personal_details(
    paystack,
):
    message = signed(
        "charge.success",
        {"reference": "tb-1", "customer": {"email": "someone@x.test"}},
    )
    assert [post(*message) for _ in range(3)] == [200, 200, 200]
    assert "someone" not in json.dumps(
        PaymentEvent.objects.values().get(), default=str
    )


@pytest.mark.django_db
def test_strange_messages_do_no_harm(paystack, settings):
    for data in ["text", None, [], 5]:
        assert post(*signed("charge.success", data)) == 400
    assert post(*signed("transfer.success", {"reference": None})) == 200
    assert post(*signed("charge.success", {"reference": "x" * 300_000})) == 413
    assert post(*signed("charge.success", {"reference": "unknown"})) == 200
    assert payments.process_events() == (1, 0)
    assert Client().get(URL).status_code == 405
    settings.PAYSTACK_SECRET_KEY = ""
    assert (
        post(*signed("charge.success", {"reference": "tb-1"}, key="")) == 404
    )


@pytest.mark.django_db
def test_the_message_is_checked_with_paystack_before_anything_is_paid(
    acme, paystack
):
    """Even a correctly signed message is only a hint."""
    bill = services.start_subscription(
        customer=acme.customer, plan=acme.plan, actor=acme.owner
    ).invoices.get()
    payments.start_checkout(bill)
    payment = bill.payments.get()
    post(
        *signed(
            "charge.success",
            {"reference": payment.reference, "status": "success"},
        )
    )
    payments.process_events()
    bill.refresh_from_db()
    assert bill.status == "open"

    paystack.customer_pays(payment)
    post(
        *signed(
            "charge.success", {"reference": payment.reference, "again": True}
        )
    )
    paystack.broken = httpx.ConnectError("Down")
    assert payments.process_events() == (0, 1)
    paystack.broken = None
    assert payments.process_events() == (1, 0)
    assert payments.process_events() == (0, 0)
    bill.refresh_from_db()
    assert bill.status == "paid"


@pytest.mark.django_db
def test_a_refund_message_updates_the_refund(acme, paystack):
    bill = services.start_subscription(
        customer=acme.customer, plan=acme.plan, actor=acme.owner
    ).invoices.get()
    payments.start_checkout(bill)
    payment = bill.payments.get()
    paystack.customer_pays(payment)
    payments.check_invoice(bill)
    payment.refresh_from_db()
    refund = payments.refund_payment(
        payment,
        request_id="7b0c1f0e-4b7e-4c39-9f0c-2f1f8f0f6a11",
        amount_minor=100,
        reason="Late",
        actor=acme.owner,
    )
    paystack.finish_refund(refund)
    post(
        *signed(
            "refund.processed",
            {
                "transaction_reference": payment.reference,
                "status": "processed",
            },
        )
    )
    payments.process_events()
    refund.refresh_from_db()
    assert refund.status == "processed"


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"PAYSTACK_SECRET_KEY": "sk_live_123"}, "must be a test key"),
        (
            {"PAYSTACK_URL": "http://elsewhere.test", "DEBUG": "false"},
            "only be changed in development",
        ),
    ],
)
def test_the_app_does_not_start_with_unsafe_payment_settings(changes, message):
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-B", "-c", "import config.settings"],
        cwd=Path(__file__).parent.parent,
        env=os.environ
        | {"SECRET_KEY": "x" * 60, "ALLOWED_HOSTS": "x.test"}
        | changes,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert message in result.stderr


def test_a_live_server_takes_no_test_payments():
    """Otherwise a test card could settle a real invoice."""
    result = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-B",
            "-c",
            "from config import settings as s; print([s.PAYSTACK_SECRET_KEY])",
        ],
        cwd=Path(__file__).parent.parent,
        env=os.environ
        | {
            "SECRET_KEY": "x" * 60,
            "DEBUG": "false",
            "PAYSTACK_SECRET_KEY": "sk_test_123",
            "PAYSTACK_URL": "https://api.paystack.co",
        },
        capture_output=True,
        text=True,
    )
    assert result.stdout.strip() == "['']", result.stderr
