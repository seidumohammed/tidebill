import uuid

from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

from workspaces.models import Workspace


class Currency(models.TextChoices):
    """Only currencies with 100 smaller units.

    Yen and similar would need different rounding.
    """

    GHS = "GHS", "Ghanaian cedi"
    USD = "USD", "US dollar"
    EUR = "EUR", "Euro"
    GBP = "GBP", "Pound sterling"
    NGN = "NGN", "Nigerian naira"
    KES = "KES", "Kenyan shilling"


class Interval(models.TextChoices):
    MONTH = "month", "Monthly"
    YEAR = "year", "Yearly"


class ArchivableQuerySet(models.QuerySet):
    def active(self):
        return self.filter(archived_at=None)

    def archived(self):
        return self.exclude(archived_at=None)


class WorkspaceRecord(models.Model):
    """Shared by everything a workspace owns.

    Records are archived, never deleted.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    archived_at = models.DateTimeField(null=True, blank=True)

    objects = ArchivableQuerySet.as_manager()

    class Meta:
        abstract = True

    def set_archived(self, archived):
        """Return False when there was nothing to change.

        Repeating a request is then harmless.
        """
        if archived == (self.archived_at is not None):
            return False
        self.archived_at = timezone.now() if archived else None
        self.save(update_fields=["archived_at", "updated_at"])
        return True


class Customer(WorkspaceRecord):
    workspace = models.ForeignKey(
        Workspace, on_delete=models.CASCADE, related_name="customers"
    )
    name = models.CharField(max_length=120)
    email = models.EmailField()
    company = models.CharField(max_length=120, blank=True)
    notes = models.TextField(max_length=1000, blank=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(
                "workspace",
                Lower("email"),
                name="customer_email_unique_in_workspace",
            ),
        ]
        indexes = [
            models.Index(fields=["workspace", "name"], name="customer_by_name")
        ]

    def __str__(self):
        return self.name


class Plan(WorkspaceRecord):
    workspace = models.ForeignKey(
        Workspace, on_delete=models.CASCADE, related_name="plans"
    )
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=200, blank=True)
    amount_minor = models.PositiveBigIntegerField(
        help_text="Price in the smallest unit: 4900 is 49.00."
    )
    currency = models.CharField(max_length=3, choices=Currency)
    interval = models.CharField(max_length=5, choices=Interval)
    trial_days = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["amount_minor", "name", "id"]
        constraints = [
            models.UniqueConstraint(
                "workspace",
                Lower("name"),
                condition=models.Q(archived_at=None),
                name="active_plan_name_unique_in_workspace",
            ),
            models.CheckConstraint(
                condition=models.Q(amount_minor__gt=0),
                name="plan_amount_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(trial_days__lte=90),
                name="plan_trial_at_most_90_days",
            ),
            models.CheckConstraint(
                condition=models.Q(currency__in=Currency.values),
                name="plan_currency_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(interval__in=Interval.values),
                name="plan_interval_valid",
            ),
        ]

    def __str__(self):
        return self.name


class Subscription(models.Model):
    """A customer's agreement to pay for a plan.

    The current period runs from current_period_start up to, but not
    including, current_period_end. Change these rows through
    billing.services, which locks them and keeps the rules.
    """

    class Status(models.TextChoices):
        TRIALING = "trialing", "In trial"
        ACTIVE = "active", "Active"
        CANCELLED = "cancelled", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(
        Workspace, on_delete=models.CASCADE, related_name="subscriptions"
    )
    customer = models.ForeignKey(
        Customer, on_delete=models.RESTRICT, related_name="subscriptions"
    )
    plan = models.ForeignKey(
        Plan, on_delete=models.RESTRICT, related_name="subscriptions"
    )
    scheduled_plan = models.ForeignKey(
        Plan,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="+",
        help_text="Starts at renewal.",
    )
    status = models.CharField(max_length=10, choices=Status)
    anchor_day = models.PositiveSmallIntegerField(
        help_text="Day of the month billing falls on."
    )
    current_period_start = models.DateField()
    current_period_end = models.DateField()
    cancel_at_period_end = models.BooleanField(default=False)
    ended_on = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["customer"],
                condition=~models.Q(status="cancelled"),
                name="one_live_subscription_per_customer",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    status__in=["trialing", "active", "cancelled"]
                ),
                name="subscription_status_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    current_period_end__gt=models.F("current_period_start")
                ),
                name="subscription_period_forward",
            ),
            models.CheckConstraint(
                condition=models.Q(status="cancelled", ended_on__isnull=False)
                | (
                    ~models.Q(status="cancelled")
                    & models.Q(ended_on__isnull=True)
                ),
                name="subscription_ended_only_if_cancelled",
            ),
        ]
        indexes = [
            models.Index(
                fields=["current_period_end"],
                condition=~models.Q(status="cancelled"),
                name="subscription_due",
            ),
            models.Index(
                fields=["workspace", "-created_at"], name="subscription_recent"
            ),
        ]

    def __str__(self):
        return f"{self.customer} on {self.plan}"


class Invoice(models.Model):
    """A request for payment.

    Names and prices are copied in, so later edits never change an old
    invoice.
    """

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        PAID = "paid", "Paid"
        VOID = "void", "Void"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(
        Workspace, on_delete=models.CASCADE, related_name="invoices"
    )
    subscription = models.ForeignKey(
        Subscription, on_delete=models.RESTRICT, related_name="invoices"
    )
    customer = models.ForeignKey(
        Customer, on_delete=models.RESTRICT, related_name="invoices"
    )
    plan = models.ForeignKey(
        Plan, on_delete=models.RESTRICT, related_name="invoices"
    )
    number = models.PositiveIntegerField()
    customer_name = models.CharField(max_length=120)
    customer_email = models.EmailField()
    status = models.CharField(
        max_length=5, choices=Status, default=Status.OPEN
    )
    currency = models.CharField(max_length=3, choices=Currency)
    total_minor = models.PositiveBigIntegerField()
    period_start = models.DateField()
    period_end = models.DateField()
    issued_on = models.DateField()
    due_on = models.DateField()
    paid_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-number"]
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "number"],
                name="invoice_number_unique_in_workspace",
            ),
            # The last line of defence against billing a customer twice
            # for the same period.
            models.UniqueConstraint(
                fields=["subscription", "period_start"],
                name="one_invoice_per_period",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["open", "paid", "void"]),
                name="invoice_status_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(status="paid", paid_at__isnull=False)
                | (~models.Q(status="paid") & models.Q(paid_at__isnull=True)),
                name="invoice_paid_at_only_if_paid",
            ),
        ]

    def __str__(self):
        return self.label

    @property
    def label(self):
        return f"INV-{self.number:05}"


def _payment_reference():
    return f"tb-{uuid.uuid4().hex}"


def _refund_reference():
    return f"rf-{uuid.uuid4().hex}"


class Payment(models.Model):
    """Money for an invoice:

    one try at paying online, or a payment recorded by hand. See
    billing.payments.
    """

    class Method(models.TextChoices):
        PAYSTACK = "paystack", "Paystack"
        MANUAL = "manual", "Recorded by hand"

    class Status(models.TextChoices):
        PENDING = "pending", "Not finished"
        SUCCEEDED = "succeeded", "Received"
        FAILED = "failed", "Not completed"
        REVIEW = "review", "Needs checking"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(
        Workspace, on_delete=models.CASCADE, related_name="payments"
    )
    invoice = models.ForeignKey(
        Invoice, on_delete=models.CASCADE, related_name="payments"
    )
    reference = models.CharField(
        max_length=60, unique=True, default=_payment_reference
    )
    method = models.CharField(max_length=8, choices=Method)
    status = models.CharField(
        max_length=9, choices=Status, default=Status.PENDING
    )
    amount_minor = models.PositiveBigIntegerField()
    fee_minor = models.PositiveBigIntegerField(
        default=0, help_text="Kept by the payment provider."
    )
    currency = models.CharField(max_length=3, choices=Currency)
    is_extra = models.BooleanField(
        default=False,
        help_text=(
            "Arrived when the invoice was already paid or void, so it is owed"
            " back."
        ),
    )
    checkout_url = models.URLField(max_length=500, blank=True)
    provider_id = models.CharField(max_length=60, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount_minor__gt=0),
                name="payment_amount_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(fee_minor__lte=models.F("amount_minor")),
                name="payment_fee_within_amount",
            ),
            models.CheckConstraint(
                condition=models.Q(status="succeeded", paid_at__isnull=False)
                | (
                    ~models.Q(status="succeeded")
                    & models.Q(paid_at__isnull=True)
                ),
                name="payment_paid_at_only_if_received",
            ),
            # Paying twice is possible, but only one payment can settle
            # the invoice.
            models.UniqueConstraint(
                fields=["invoice"],
                condition=models.Q(status="succeeded", is_extra=False),
                name="one_payment_settles_an_invoice",
            ),
        ]
        indexes = [
            models.Index(
                fields=["created_at"],
                condition=models.Q(status="pending"),
                name="payment_unfinished",
            ),
        ]

    def __str__(self):
        return self.reference

    def reserved_minor(self):
        """Refunded, or on its way back.

        A failed refund frees its amount again.
        """
        live = self.refunds.exclude(status=Refund.Status.FAILED)
        return live.aggregate(total=models.Sum("amount_minor"))["total"] or 0


class Refund(models.Model):
    """Money sent back to a customer, in full or in part."""

    class Status(models.TextChoices):
        PENDING = "pending", "On its way"
        ATTENTION = "attention", "Needs help in Paystack"
        PROCESSED = "processed", "Refunded"
        FAILED = "failed", "Failed"

    FINISHED = (Status.PROCESSED, Status.FAILED)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    payment = models.ForeignKey(
        Payment, on_delete=models.CASCADE, related_name="refunds"
    )
    request_id = models.UUIDField(
        unique=True,
        help_text="Made by the browser, so a repeat is recognised.",
    )
    reference = models.CharField(
        max_length=60, unique=True, default=_refund_reference
    )
    amount_minor = models.PositiveBigIntegerField()
    reason = models.CharField(max_length=200)
    status = models.CharField(
        max_length=9, choices=Status, default=Status.PENDING
    )
    provider_id = models.CharField(max_length=60, blank=True)
    provider_note = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount_minor__gt=0),
                name="refund_amount_positive",
            ),
        ]

    def __str__(self):
        return self.reference

    @property
    def is_finished(self):
        return self.status in self.FINISHED


class PaymentEvent(models.Model):
    """A signed message from the payment provider.

    It only says where to look, so little of it is kept.
    """

    name = models.CharField(max_length=60)
    reference = models.CharField(max_length=100)
    fingerprint = models.CharField(max_length=64, unique=True)
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["-received_at"]
        indexes = [
            models.Index(
                fields=["received_at"],
                condition=models.Q(processed_at=None),
                name="event_waiting",
            ),
        ]

    def __str__(self):
        return f"{self.name} {self.reference}"


class Account(models.TextChoices):
    RECEIVABLE = "receivable", "Owed by customers"
    PAYSTACK = "paystack", "Paystack balance"
    OUTSIDE = "outside", "Received outside Tidebill"
    CUSTOMER_CREDIT = "customer_credit", "Owed back to customers"
    REVENUE = "revenue", "Revenue"
    REFUNDS = "refunds", "Refunds"
    FEES = "fees", "Payment fees"


class LedgerEntry(models.Model):
    """One event in the books.

    The database refuses changes and entries that do not balance.
    """

    class Kind(models.TextChoices):
        INVOICE_ISSUED = "invoice_issued", "Invoice issued"
        INVOICE_VOIDED = "invoice_voided", "Invoice voided"
        PAYMENT_RECEIVED = "payment_received", "Payment received"
        PAYMENT_REFUNDED = "payment_refunded", "Payment refunded"

    workspace = models.ForeignKey(
        Workspace, on_delete=models.CASCADE, related_name="ledger_entries"
    )
    invoice = models.ForeignKey(
        Invoice, on_delete=models.CASCADE, related_name="ledger_entries"
    )
    kind = models.CharField(max_length=16, choices=Kind)
    source = models.CharField(max_length=60, unique=True)
    currency = models.CharField(max_length=3, choices=Currency)
    entry_date = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        indexes = [
            models.Index(fields=["workspace", "-id"], name="ledger_recent")
        ]
        verbose_name_plural = "ledger entries"

    def __str__(self):
        return f"{self.get_kind_display()}, {self.invoice}"


class LedgerPosting(models.Model):
    entry = models.ForeignKey(
        LedgerEntry, on_delete=models.CASCADE, related_name="postings"
    )
    account = models.CharField(max_length=15, choices=Account)
    amount_minor = models.BigIntegerField(
        help_text="Debits are positive, credits are negative."
    )

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(amount_minor=0), name="posting_not_zero"
            ),
        ]

    def __str__(self):
        return f"{self.account} {self.amount_minor}"


class Email(models.Model):
    """An email about an invoice, an invitation or an account.

    It is saved before it is sent. See billing.emails. Emails about an
    account belong to no workspace.
    """

    class Kind(models.TextChoices):
        INVOICE = "invoice", "Invoice"
        REMINDER_1 = "reminder_1", "Reminder, 1 day late"
        REMINDER_7 = "reminder_7", "Reminder, 7 days late"
        REMINDER_14 = "reminder_14", "Reminder, 14 days late"
        COPY = "copy", "Copy"
        INVITATION = "invitation", "Invitation"
        SIGN_UP = "sign_up", "Sign-up link"
        RESET = "reset", "Password reset"

    class Status(models.TextChoices):
        QUEUED = "queued", "Waiting to send"
        SENT = "sent", "Sent"
        FAILED = "failed", "Not delivered"
        SKIPPED = "skipped", "No longer needed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(
        Workspace, null=True, on_delete=models.CASCADE, related_name="emails"
    )
    invoice = models.ForeignKey(
        Invoice, null=True, on_delete=models.CASCADE, related_name="emails"
    )
    invitation = models.OneToOneField(
        "workspaces.Invitation",
        null=True,
        on_delete=models.CASCADE,
        related_name="email_sent",
    )
    kind = models.CharField(max_length=11, choices=Kind)
    to = models.EmailField()
    status = models.CharField(
        max_length=7, choices=Status, default=Status.QUEUED
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    send_after = models.DateTimeField(default=timezone.now)
    last_error = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            # People can ask for more copies. Everything automatic is
            # sent once.
            models.UniqueConstraint(
                fields=["invoice", "kind"],
                condition=~models.Q(kind="copy"),
                name="one_email_of_each_kind",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    kind="invitation",
                    workspace__isnull=False,
                    invitation__isnull=False,
                    invoice=None,
                )
                | models.Q(
                    kind__in=["sign_up", "reset"],
                    workspace=None,
                    invitation=None,
                    invoice=None,
                )
                | (
                    ~models.Q(kind__in=["invitation", "sign_up", "reset"])
                    & models.Q(
                        workspace__isnull=False,
                        invitation=None,
                        invoice__isnull=False,
                    )
                ),
                name="email_has_one_subject",
            ),
            models.CheckConstraint(
                condition=models.Q(status="sent", sent_at__isnull=False)
                | (~models.Q(status="sent") & models.Q(sent_at__isnull=True)),
                name="email_sent_at_only_if_sent",
            ),
        ]
        indexes = [
            models.Index(
                fields=["send_after"],
                condition=models.Q(status="queued"),
                name="email_waiting",
            ),
            models.Index(
                fields=["sent_at"],
                condition=models.Q(status="sent"),
                name="email_sent_lately",
            ),
        ]

    def __str__(self):
        return f"{self.get_kind_display()} to {self.to}"


class InvoiceLine(models.Model):
    invoice = models.ForeignKey(
        Invoice, on_delete=models.CASCADE, related_name="lines"
    )
    description = models.CharField(max_length=200)
    quantity = models.PositiveIntegerField(default=1)
    unit_amount_minor = models.PositiveBigIntegerField()
    amount_minor = models.PositiveBigIntegerField()

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    amount_minor=models.F("quantity")
                    * models.F("unit_amount_minor")
                ),
                name="invoice_line_adds_up",
            )
        ]

    def __str__(self):
        return self.description
