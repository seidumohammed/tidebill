import smtplib
from datetime import timedelta
from io import BytesIO

import pytest
from django.core import mail
from django.db import transaction
from django.utils import timezone
from pypdf import PdfReader

from billing import emails, services
from billing.models import Customer, Email, Invoice
from billing.pdf import invoice_pdf
from workspaces.models import Workspace

pytestmark = pytest.mark.django_db


@pytest.fixture
def bill(acme):
    """An invoice that is `late` days past its due date.

    Negative means it is not due yet.
    """

    def _bill(late=-14):
        issued = timezone.localdate() - timedelta(days=late + 14)
        subscription = services.start_subscription(
            customer=acme.customer,
            plan=acme.plan,
            actor=acme.owner,
            today=issued,
        )
        return subscription.invoices.get()

    return _bill


def broken_mail(monkeypatch, error):
    def send(self, *args, **kwargs):
        raise error

    monkeypatch.setattr(mail.EmailMessage, "send", send)


def make_due():
    Email.objects.update(send_after=timezone.now() - timedelta(seconds=1))


def pdf_text(content):
    return "".join(
        page.extract_text() for page in PdfReader(BytesIO(content)).pages
    )


# Queueing


def test_a_new_invoice_is_emailed_once_with_its_pdf(acme, bill):
    invoice = bill()
    assert (
        mail.outbox == []
    )  # Nothing goes out inside the billing transaction.
    assert emails.send_due_emails() == (1, 0)
    assert emails.send_due_emails() == (0, 0)
    [message] = mail.outbox
    assert message.to == ["cy@acme.test"] and message.reply_to == [
        "owner@acme.test"
    ]
    assert (
        message.subject == "Invoice INV-00001 from acme"
        and "USD 49.00" in message.body
    )
    name, content, kind = message.attachments[0]
    assert (name, kind) == (
        "INV-00001.pdf",
        "application/pdf",
    ) and "USD 49.00" in pdf_text(content)
    assert invoice.emails.get().status == "sent"


def test_an_invoice_that_is_undone_leaves_no_email(acme, bill):
    with pytest.raises(RuntimeError), transaction.atomic():
        bill()
        raise RuntimeError
    assert not Email.objects.exists()


@pytest.mark.parametrize(
    ("late", "kinds"),
    [
        (0, []),
        (1, ["reminder_1"]),
        (6, ["reminder_1"]),
        (7, ["reminder_7"]),
        (15, ["reminder_14"]),
    ],
)
def test_only_the_latest_reminder_is_queued(bill, late, kinds):
    invoice = bill(late)
    emails.queue_reminders()
    emails.queue_reminders()
    assert (
        list(
            invoice.emails.exclude(kind="invoice").values_list(
                "kind", flat=True
            )
        )
        == kinds
    )


def test_an_unpaid_invoice_gets_three_reminders_and_then_no_more(bill):
    invoice = bill(0)
    for day in range(60):
        emails.queue_reminders(today=invoice.due_on + timedelta(days=day))
    kinds = sorted(invoice.emails.values_list("kind", flat=True))
    assert kinds == ["invoice", "reminder_1", "reminder_14", "reminder_7"]


def test_reminders_go_to_the_corrected_address(acme, bill):
    bill(1)
    Customer.objects.filter(pk=acme.customer.pk).update(email="new@acme.test")
    emails.queue_reminders()
    assert Email.objects.get(kind="reminder_1").to == "new@acme.test"


# Sending


def test_a_reminder_is_dropped_if_the_invoice_is_paid_while_it_waits(
    acme, bill
):
    invoice = bill(1)
    emails.queue_reminders()
    services.mark_invoice_paid(invoice, actor=acme.owner)
    emails.send_due_emails()
    assert [message.subject[:7] for message in mail.outbox] == ["Invoice"]
    assert Email.objects.get(kind="reminder_1").status == "skipped"


def test_a_void_invoice_is_not_emailed(acme, bill):
    services.void_invoice(bill(), actor=acme.owner)
    assert emails.send_due_emails() == (0, 0) and mail.outbox == []


def test_a_failed_email_waits_longer_each_time_and_then_gives_up(
    acme, bill, monkeypatch
):
    bill()
    broken_mail(monkeypatch, ConnectionRefusedError("down"))
    waits = []
    for _ in range(emails.MAX_ATTEMPTS):
        assert emails.send_due_emails() == (0, 1)
        email = Email.objects.get()
        waits.append(
            round((email.send_after - timezone.now()).total_seconds() / 60)
        )
        assert emails.send_due_emails() == (0, 0)  # Not due again yet.
        make_due()
    assert waits[:4] == [1, 5, 30, 240] and email.status == "failed"
    assert acme.workspace.activity.first().action == "invoice.could_not_email"


def test_a_temporary_failure_recovers(bill, monkeypatch):
    bill()
    with monkeypatch.context() as patch:
        broken_mail(patch, TimeoutError())
        emails.send_due_emails()
    make_due()
    assert emails.send_due_emails() == (1, 0)
    assert (
        Email.objects.get().status == "sent"
        and Email.objects.get().last_error == ""
    )


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (
            smtplib.SMTPRecipientsRefused(
                {"cy@acme.test": (550, b"no such user")}
            ),
            "failed",
        ),
        (
            smtplib.SMTPRecipientsRefused(
                {"cy@acme.test": (451, b"try later")}
            ),
            "queued",
        ),
        (smtplib.SMTPAuthenticationError(535, b"bad password"), "queued"),
    ],
)
def test_only_permanent_refusals_give_up_at_once(
    bill, monkeypatch, error, status
):
    bill()
    broken_mail(monkeypatch, error)
    emails.send_due_emails()
    assert Email.objects.get().status == status


def test_an_email_whose_worker_died_is_tried_again(bill):
    bill()
    assert (
        emails._claim(timezone.now()).attempts == 1
    )  # Claimed, then the worker dies.
    assert emails.send_due_emails() == (0, 0)
    make_due()
    assert emails.send_due_emails() == (1, 0)


def test_one_bad_email_does_not_stop_the_rest(acme, bill, monkeypatch):
    bill()
    other = Customer.objects.create(
        workspace=acme.workspace, name="Bo", email="bo@acme.test"
    )
    services.start_subscription(
        customer=other, plan=acme.plan, actor=acme.owner
    )
    real = emails.invoice_pdf

    def fussy(invoice):
        if invoice.number == 1:
            raise ValueError("cannot draw this")
        return real(invoice)

    monkeypatch.setattr(emails, "invoice_pdf", fussy)
    assert emails.send_due_emails() == (1, 1)


def test_demo_workspaces_never_send_email(acme, bill):
    Workspace.objects.filter(pk=acme.workspace.pk).update(is_demo=True)
    acme.customer.refresh_from_db()
    bill(1)
    emails.queue_reminders()
    assert emails.send_due_emails() == (0, 0) and mail.outbox == []
    assert set(Email.objects.values_list("status", flat=True)) == {"demo"}


def test_without_a_mail_server_emails_wait(bill, settings):
    bill()
    settings.MAILERS = {}
    assert emails.send_due_emails() == (0, 0)
    assert (Email.objects.get().status, Email.objects.get().attempts) == (
        "queued",
        0,
    )


def test_a_workspace_name_cannot_add_email_headers(acme, bill):
    Workspace.objects.filter(pk=acme.workspace.pk).update(
        name="Acme\r\nBcc: victim@x.test"
    )
    acme.customer.refresh_from_db()
    bill()
    emails.send_due_emails()
    assert "\nBcc:" not in mail.outbox[0].message().as_string()


# The API


def test_sending_a_copy(acme, bill):
    invoice = bill()
    url = acme.url(f"invoices/{invoice.pk}/send/")
    assert (
        acme.manager_client.post(url).status_code == 409
    )  # The first email is still waiting.
    emails.send_due_emails()
    sent = acme.manager_client.post(url).json()
    statuses = {email["kind"]: email["status"] for email in sent["emails"]}
    assert statuses == {"invoice": "sent", "copy": "queued"}
    assert acme.viewer_client.post(url).status_code == 403
    emails.send_due_emails()
    services.void_invoice(invoice, actor=acme.owner)
    assert acme.manager_client.post(url).status_code == 409


def test_pdf_download_is_limited_to_the_workspace(acme, rival, bill):
    invoice = bill()
    response = acme.viewer_client.get(acme.url(f"invoices/{invoice.pk}/pdf/"))
    assert (
        response["Content-Type"] == "application/pdf"
        and "INV-00001.pdf" in response["Content-Disposition"]
    )
    assert "INV-00001" in pdf_text(response.content)
    assert (
        rival.owner_client.get(
            acme.url(f"invoices/{invoice.pk}/pdf/")
        ).status_code
        == 404
    )
    assert (
        rival.owner_client.get(
            rival.url(f"invoices/{invoice.pk}/pdf/")
        ).status_code
        == 404
    )


def test_pdf_prints_names_as_typed(bill):
    invoice = bill()
    invoice.customer_name = (
        'Ɛsi Ɔfori <img src="http://127.0.0.1/x"/> & Łukasz'
    )
    content = invoice_pdf(invoice)
    assert invoice.customer_name in " ".join(pdf_text(content).split())
    assert content == invoice_pdf(invoice)


def test_pdf_shows_a_paid_invoice_as_paid(acme, bill):
    paid = services.mark_invoice_paid(bill(), actor=acme.owner)
    assert "Paid on" in pdf_text(invoice_pdf(Invoice.objects.get(pk=paid.pk)))
