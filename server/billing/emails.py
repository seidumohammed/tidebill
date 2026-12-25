"""Email to customers, teammates and account holders, in two steps.

1. An Email row is saved in the same transaction as the invoice or
   invitation. Either both exist or neither does.
2. A job sends the rows that are waiting. If it fails, the row is still
   there to try again.

Sending from inside the billing transaction would be wrong in both
directions: the email could go out for an invoice that is then undone,
and a slow mail server would hold database locks.
"""

import logging
import smtplib
from datetime import timedelta
from email.utils import formataddr, parseaddr

from django.conf import settings
from django.core import mail
from django.db import transaction
from django.utils import timezone

from accounts import links
from accounts.models import User
from config import runner
from workspaces.models import Role
from workspaces.services import record

from .formats import format_day, format_money
from .models import Email, Invoice
from .pdf import invoice_pdf

logger = logging.getLogger(__name__)
Kind, Status = Email.Kind, Email.Status

# A claimed email is hidden from other workers for this long. If its
# worker dies, it is tried again after.
CLAIM = timedelta(minutes=10)
RETRY_AFTER = [
    timedelta(minutes=1),
    timedelta(minutes=5),
    timedelta(minutes=30),
    timedelta(hours=4),
]
MAX_ATTEMPTS = len(RETRY_AFTER) + 1
REMINDERS = [
    (1, Kind.REMINDER_1),
    (7, Kind.REMINDER_7),
    (14, Kind.REMINDER_14),
]  # Days after the due date.
ACCOUNT = [Kind.SIGN_UP, Kind.RESET]
# Links older than this are not worth sending.
ACCOUNT_LASTS = timedelta(hours=1)
# Nobody can fill a stranger's inbox by typing their address.
MAX_TO_ONE_ADDRESS = 3
# The mail service allows so many a day. Some are kept for sign-ups and
# password resets, so that busy businesses cannot lock people out.
KEPT_FOR_ACCOUNTS = 0.3
TRY_LIMIT_AGAIN = timedelta(hours=1)


# Step 1: queue


def queue_email(invoice, kind, *, to):
    """Call inside the transaction that makes the email necessary."""
    return _queue(
        workspace=invoice.workspace, invoice=invoice, kind=kind, to=to
    )


def queue_invitation(invitation):
    return _queue(
        workspace=invitation.workspace,
        invitation=invitation,
        kind=Kind.INVITATION,
        to=invitation.email,
    )


def queue_account_email(kind, *, to):
    """Send a link to an address someone typed.

    It is saved even if no account has the address. That is found out
    when sending, so the visitor cannot tell from the answer or from
    how long it took.
    """
    lately = Email.objects.filter(
        workspace=None, to=to, created_at__gt=timezone.now() - ACCOUNT_LASTS
    )
    if lately.count() < MAX_TO_ONE_ADDRESS:
        _queue(kind=kind, to=to)


def _queue(**details):
    email = Email.objects.create(**details)
    transaction.on_commit(runner.wake)
    return email


def forget_old_account_emails():
    """Not everyone who types an address goes on to use Tidebill."""
    old = timezone.now() - timedelta(days=7)
    Email.objects.filter(workspace=None, created_at__lt=old).delete()


def queue_reminders(*, today=None, invoices=None):
    """Queue at most one reminder for each overdue invoice:

    the latest that applies.

    An invoice found 20 days late gets the 14-day reminder, not three at
    once. Safe to run twice: a unique constraint allows one of each kind
    per invoice.
    """
    today = today or timezone.localdate()
    overdue = (Invoice.objects.all() if invoices is None else invoices).filter(
        status=Invoice.Status.OPEN
    )
    queued = failed = 0
    for index, (days, kind) in enumerate(REMINDERS):
        due = overdue.filter(due_on__lte=today - timedelta(days=days)).exclude(
            emails__kind=kind
        )
        if index + 1 < len(REMINDERS):
            due = due.filter(
                due_on__gt=today - timedelta(days=REMINDERS[index + 1][0])
            )
        for pk in list(due.values_list("pk", flat=True)):
            try:
                queued += _queue_reminder(pk, kind)
            except Exception:
                logger.exception(
                    "Could not queue a reminder for invoice %s", pk
                )
                failed += 1
    return queued, failed


@transaction.atomic
def _queue_reminder(invoice_id, kind):
    # The lock makes a second run wait here, then see that the reminder
    # exists.
    invoice = Invoice.objects.select_for_update(no_key=True).get(pk=invoice_id)
    if (
        invoice.status != Invoice.Status.OPEN
        or invoice.emails.filter(kind=kind).exists()
    ):
        return False
    # The customer's current address: they may have corrected it since
    # the invoice was issued.
    queue_email(invoice, kind, to=invoice.customer.email)
    record(invoice.workspace, None, "invoice.queued_reminder_for", invoice)
    return True


# Step 2: send


def send_due_emails(*, limit=200):
    """Send what is waiting.

    Any number of workers can run this at once. Returns (sent, not
    sent).
    """
    if "default" not in mail.mailers:
        if Email.objects.filter(status=Status.QUEUED).exists():
            logger.warning("Emails are waiting, but EMAIL_URL is not set.")
        return 0, 0
    sent = failed = 0
    now = timezone.now()
    for _ in range(limit):
        email = _claim(now)
        if email is None:
            break
        if email.status == Status.QUEUED and not email.over_limit:
            if _send(email):
                sent += 1
            else:
                failed += 1
    return sent, failed


def seconds_until_next(*, at_most):
    if "default" not in mail.mailers:
        return at_most
    next_at = (
        Email.objects.filter(status=Status.QUEUED)
        .order_by("send_after")
        .values_list("send_after", flat=True)
        .first()
    )
    if next_at is None:
        return at_most
    wait = (next_at - timezone.now()).total_seconds()
    return min(max(wait, 1), at_most)


@transaction.atomic
def _claim(now):
    """Take the next email and commit at once.

    No lock is held while talking to the mail server.
    """
    email = (
        Email.objects.select_for_update(
            no_key=True, of=("self",), skip_locked=True
        )
        .select_related(
            "workspace", "invoice__workspace", "invitation__workspace"
        )
        .filter(status=Status.QUEUED, send_after__lte=now)
        .order_by("send_after", "created_at")
        .first()
    )
    if email is None:
        return None
    email.over_limit = False
    if not _still_needed(email):
        email.status = Status.SKIPPED
    elif (
        email.attempts >= MAX_ATTEMPTS
    ):  # The worker died during the last attempt.
        _give_up(email, "The last attempt did not finish.")
    elif _over_the_limit(email):
        email.over_limit = True
        email.send_after = timezone.now() + TRY_LIMIT_AGAIN
    else:
        email.attempts += 1
        email.send_after = timezone.now() + CLAIM
    email.save()
    return email


def _over_the_limit(email):
    """Hold back a business that sends too much.

    Anyone can sign up, so one account must not be able to use up the
    day's email for everyone, or send spam in bulk.
    """
    if email.workspace_id is None:
        return False
    lately = Email.objects.filter(
        status=Status.SENT, sent_at__gt=timezone.now() - timedelta(days=1)
    )
    theirs = lately.filter(workspace=email.workspace_id).count()
    if theirs >= settings.EMAILS_PER_WORKSPACE:
        return True
    shared = settings.EMAILS_PER_DAY * (1 - KEPT_FOR_ACCOUNTS)
    return lately.exclude(workspace=None).count() >= shared


def _still_needed(email):
    """Check that the email still makes sense.

    The invoice may have been paid or voided, or the invitation
    withdrawn, while the email waited.
    """
    if email.kind in ACCOUNT:
        if email.created_at < timezone.now() - ACCOUNT_LASTS:
            return False
        return email.kind == Kind.SIGN_UP or _account(email) is not None
    if email.kind == Kind.INVITATION:
        return email.invitation.is_open
    if email.kind in (Kind.INVOICE, Kind.COPY):
        return email.invoice.status != Invoice.Status.VOID
    return email.invoice.status == Invoice.Status.OPEN


def _send(email):
    """Send one email and save the result.

    If the process dies between the two, the email goes out again after
    CLAIM. Email has no way to rule that out. A rare second copy is
    better than an invoice nobody received. Over SMTP the Message-ID
    stays the same, so mail programs can spot the duplicate.
    """
    try:
        _message(email).send()
    except Exception as error:
        logger.warning(
            "Email %s, attempt %s: %s",
            email.pk,
            email.attempts,
            type(error).__name__,
        )
        with transaction.atomic():
            email.last_error = f"{type(error).__name__}: {error}"[:500]
            if _is_permanent(error) or email.attempts >= MAX_ATTEMPTS:
                _give_up(email, email.last_error)
            else:
                email.send_after = (
                    timezone.now() + RETRY_AFTER[email.attempts - 1]
                )
            email.save()
        return False
    email.status, email.sent_at, email.last_error = (
        Status.SENT,
        timezone.now(),
        "",
    )
    email.save()
    return True


def _is_permanent(error):
    """Tell a permanent failure from one worth trying again.

    Codes from 500 mean "do not try again", such as an address that does
    not exist.
    """
    if isinstance(error, smtplib.SMTPRecipientsRefused):
        return all(code >= 500 for code, _ in error.recipients.values())
    # Signing in to the mail server fails with a 5xx code too, but that
    # is our fault and can be fixed.
    if isinstance(error, smtplib.SMTPAuthenticationError):
        return False
    return (
        isinstance(error, smtplib.SMTPResponseException)
        and error.smtp_code >= 500
    )


def _give_up(email, reason):
    email.status, email.last_error = Status.FAILED, reason
    if email.kind in ACCOUNT:
        logger.error("Could not send email %s: %s", email.pk, reason)
    elif email.kind == Kind.INVITATION:
        record(email.workspace, None, "invitation.could_not_email", email.to)
    else:
        record(
            email.workspace,
            None,
            "invoice.could_not_email",
            f"{email.invoice} to {email.to}",
        )


def _how_to_pay(invoice):
    from .payments import (
        can_pay_online,
        pay_url,
    )  # Imported here because payments builds on this module.

    return (
        f"\n\nPay online: {pay_url(invoice)}"
        if can_pay_online(invoice)
        else ""
    )


def _one_line(text):
    """Remove line breaks from text that people typed.

    One in a name could otherwise add headers or paragraphs.
    """
    return " ".join(text.split())


def _message_id(email):
    sender = parseaddr(settings.DEFAULT_FROM_EMAIL)[1]
    return {"Message-ID": f"<{email.pk}@{sender.partition('@')[2]}>"}


def _message(email):
    if email.kind in ACCOUNT:
        return _account_message(email)
    if email.kind == Kind.INVITATION:
        return _invitation_message(email)
    return _invoice_message(email)


def _account(email):
    return User.objects.filter(email=email.to, is_active=True).first()


def _account_message(email):
    """The link is made here, so it is never stored."""
    user = _account(email)
    if user:
        text = (
            "Choose a new password for your Tidebill account:"
            f" {links.reset_url(user)}\n\nThe link works once, for one hour."
        )
        if email.kind == Kind.SIGN_UP:
            subject = "You already have a Tidebill account"
            text = (
                "Someone, probably you, tried to sign up with this address,"
                " which already has an account. You can sign in here:"
                f" {settings.SITE_URL}/\n\nForgotten your password? {text}"
            )
        else:
            subject = "Choose a new Tidebill password"
    else:
        subject = "Finish signing up for Tidebill"
        text = (
            "Open this link to choose a password and name your business:"
            f" {links.sign_up_url(email.to)}\n\nIt works once, for 24 hours."
        )
    return mail.EmailMessage(
        subject=subject,
        body=(
            f"{text}\n\nIf this was not you, ignore this email. Nothing"
            " will change.\n"
        ),
        from_email=_from_tidebill(),
        to=[email.to],
        headers=_message_id(email),
    )


def _from_tidebill():
    return formataddr(("Tidebill", parseaddr(settings.DEFAULT_FROM_EMAIL)[1]))


def _invitation_message(email):
    from workspaces.team import (
        invitation_url,
    )  # Imported here because the team code builds on this module.

    invitation = email.invitation
    workspace, inviter = (
        _one_line(invitation.workspace.name),
        _one_line(invitation.invited_by_name),
    )
    return mail.EmailMessage(
        subject=f"Join {workspace} on Tidebill",
        body=(
            f"{inviter} has invited you to {workspace} on Tidebill, as"
            f" {invitation.role}.\n\nAccept the invitation:"
            f" {invitation_url(invitation)}\n\nThe link works once, until"
            f" {format_day(invitation.expires_at.date())}. If you were not"
            " expecting this, you can ignore it.\n"
        ),
        from_email=_from_tidebill(),
        to=[email.to],
        headers=_message_id(email),
    )


def _invoice_message(email):
    invoice, workspace = email.invoice, email.invoice.workspace
    seller = _one_line(workspace.name)
    total, due = (
        format_money(invoice.total_minor, invoice.currency),
        format_day(invoice.due_on),
    )
    if email.kind in (Kind.INVOICE, Kind.COPY):
        subject = f"Invoice {invoice} from {seller}"
        text = f"Your invoice for {total} is attached."
        if invoice.status == Invoice.Status.PAID:
            text += " It has been paid, so there is nothing to do."
        else:
            text += f" Please pay it by {due}." + _how_to_pay(invoice)
    else:
        subject = f"Reminder: invoice {invoice} from {seller} is overdue"
        text = (
            f"Invoice {invoice} for {total} was due on {due}, and we have not"
            " recorded a payment.\n\nIf you have paid in the last few days,"
            " please ignore this message. The invoice is attached."
            + _how_to_pay(invoice)
        )
    sender = parseaddr(settings.DEFAULT_FROM_EMAIL)[1]
    owner = (
        workspace.memberships.filter(role=Role.OWNER)
        .select_related("user")
        .order_by("pk")
        .first()
    )
    message = mail.EmailMessage(
        subject=subject,
        body=f"Hello {invoice.customer_name},\n\n{text}\n\n{seller}\n",
        from_email=formataddr((seller, sender)),
        to=[email.to],
        reply_to=[owner.user.email] if owner else None,
        headers=_message_id(email),
    )
    message.attach(f"{invoice}.pdf", invoice_pdf(invoice), "application/pdf")
    return message
