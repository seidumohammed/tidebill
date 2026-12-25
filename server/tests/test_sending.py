"""Real delivery: Brevo, daily limits and the thread that sends."""

import json
from uuid import uuid4

import httpx
import pytest
from django.core import mail

from billing import emails
from billing.models import Email
from billing.services import start_subscription
from config import brevo, runner

pytestmark = pytest.mark.django_db


@pytest.fixture
def brevo_api(settings, monkeypatch):
    settings.MAILERS = {
        "default": {
            "BACKEND": "config.brevo.BrevoBackend",
            "OPTIONS": {"api_key": "test-key"},
        }
    }
    settings.DEFAULT_FROM_EMAIL = "bills@tidebill.test"

    class Api:
        status, answer = 201, {"messageId": "<1@brevo>"}
        requests = []

    def handle(request):
        Api.requests.append(request)
        return httpx.Response(Api.status, json=Api.answer)

    client = httpx.Client(transport=httpx.MockTransport(handle))
    Api.requests = []
    monkeypatch.setattr(brevo.httpx, "post", client.post)
    return Api


def invoice_of(business):
    """A new customer each time, so one business can have several."""
    customer = business.workspace.customers.create(
        name="Cy", email=f"{uuid4().hex[:8]}@acme.test"
    )
    return start_subscription(
        customer=customer, plan=business.plan, actor=business.owner
    ).invoices.get()


def test_an_invoice_through_brevo(acme, brevo_api):
    acme.workspace.name = "Bits & <Bobs>"
    acme.workspace.save()
    invoice = invoice_of(acme)
    assert emails.send_due_emails() == (1, 0)
    [request] = brevo_api.requests
    body = json.loads(request.content)
    assert str(request.url) == "https://api.brevo.com/v3/smtp/email"
    assert request.headers["api-key"] == "test-key"
    assert body["sender"] == {
        "email": "bills@tidebill.test",
        "name": "Bits & <Bobs>",
    }
    assert body["to"] == [{"email": invoice.customer_email}]
    assert body["replyTo"] == {"email": "owner@acme.test"}
    assert body["attachment"][0]["name"] == "INV-00001.pdf"
    assert body["attachment"][0]["content"].startswith("JVBERi")
    assert "Bits &amp; &lt;Bobs&gt;" in body["htmlContent"]


def test_only_our_own_links_can_be_clicked(brevo_api, settings):
    page = brevo._as_html(
        f"Hi evil.test https://evil.test/x\n\nOpen {settings.SITE_URL}/a#b-c.d"
    )
    assert page.count("<a ") == 1
    assert f'href="{settings.SITE_URL}/a#b-c.d"' in page


@pytest.mark.parametrize("status", [400, 401, 429, 500])
def test_an_email_brevo_refuses_is_tried_again(acme, brevo_api, status):
    invoice = invoice_of(acme)
    brevo_api.status = status
    brevo_api.answer = {"code": "unauthorized", "message": "Key not found"}
    assert emails.send_due_emails() == (0, 1)
    email = invoice.emails.get()
    assert email.status == "queued" and "Key not found" in email.last_error
    assert "test-key" not in email.last_error


def test_one_business_cannot_use_up_the_days_email(acme, rival, settings):
    settings.EMAILS_PER_WORKSPACE = 1
    first, second = invoice_of(acme), invoice_of(acme)
    other = invoice_of(rival)
    assert emails.send_due_emails() == (2, 0)
    statuses = [i.emails.get().status for i in (first, second, other)]
    assert statuses == ["sent", "queued", "sent"]
    assert second.emails.get().attempts == 0
    assert emails.seconds_until_next(at_most=9999) > 3000


def test_some_email_is_kept_for_people_signing_in(acme, rival, settings):
    settings.EMAILS_PER_DAY = 1
    invoice_of(acme)
    invoice_of(rival)
    emails.queue_account_email(Email.Kind.RESET, to="owner@acme.test")
    emails.send_due_emails()
    assert [m.to for m in mail.outbox if "/reset#" in m.body] == [
        ["owner@acme.test"]
    ]
    assert len(mail.outbox) == 2


@pytest.mark.django_db(transaction=True)
def test_saving_an_email_wakes_the_sender(acme):
    runner._wake.clear()
    emails.queue_account_email(Email.Kind.SIGN_UP, to="a@a.test")
    assert runner._wake.is_set()


@pytest.mark.django_db(transaction=True)
def test_the_runner_sends_and_then_sleeps_until_something_is_due(
    acme, settings
):
    emails.queue_account_email(Email.Kind.SIGN_UP, to="a@a.test")
    assert runner.run_once() == runner.HOUR
    assert len(mail.outbox) == 1
    invoice_of(acme)
    assert runner.run_once(everything=True) == runner.HOUR
    assert len(mail.outbox) == 2
    # With nothing to send through, it must not spin.
    settings.MAILERS = {}
    invoice_of(acme)
    assert runner.run_once() == runner.HOUR


def test_a_failed_run_does_not_end_the_runner(monkeypatch):
    def broken(**options):
        raise RuntimeError

    monkeypatch.setattr(emails, "send_due_emails", broken)
    monkeypatch.setattr(runner.connections, "close_all", lambda: None)
    assert runner.run_once() == 60
