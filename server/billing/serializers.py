from django.utils import timezone
from rest_framework import serializers

from .models import (
    Account,
    Customer,
    Email,
    Invoice,
    InvoiceLine,
    LedgerEntry,
    LedgerPosting,
    Payment,
    Plan,
    Refund,
    Subscription,
)
from .payments import can_pay_online, pay_url

MAX_AMOUNT_MINOR = 100_000_000_00


class CustomerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Customer
        fields = [
            "id",
            "name",
            "email",
            "company",
            "notes",
            "created_at",
            "archived_at",
        ]
        read_only_fields = ["archived_at"]

    def validate_email(self, value):
        return value.lower()


class PlanSerializer(serializers.ModelSerializer):
    PRICE_FIELDS = ("amount_minor", "currency", "interval")

    amount_minor = serializers.IntegerField(
        min_value=1, max_value=MAX_AMOUNT_MINOR
    )
    trial_days = serializers.IntegerField(min_value=0, max_value=90, default=0)

    class Meta:
        model = Plan
        fields = [
            "id",
            "name",
            "description",
            "amount_minor",
            "currency",
            "interval",
            "trial_days",
            "created_at",
            "archived_at",
        ]
        read_only_fields = ["archived_at"]

    def validate(self, data):
        if self.instance:
            changed = [
                f
                for f in self.PRICE_FIELDS
                if f in data and data[f] != getattr(self.instance, f)
            ]
            if changed:
                message = (
                    "A plan's price cannot change. Archive this plan and"
                    " create a new one."
                )
                raise serializers.ValidationError(
                    {field: [message] for field in changed}
                )
        return data


class WorkspaceRelatedField(serializers.PrimaryKeyRelatedField):
    """Accepts only records in the workspace being used.

    Anyone else's looks like it does not exist.
    """

    def get_queryset(self):
        view = self.context.get("view")
        if view is None or getattr(view, "swagger_fake_view", False):
            return super().get_queryset().none()
        return super().get_queryset().filter(workspace=view.workspace)


class SubscriptionCustomerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Customer
        fields = ["id", "name", "email"]


class SubscriptionSerializer(serializers.ModelSerializer):
    customer = SubscriptionCustomerSerializer()
    plan = PlanSerializer()
    scheduled_plan = PlanSerializer(allow_null=True)

    class Meta:
        model = Subscription
        fields = [
            "id",
            "customer",
            "plan",
            "scheduled_plan",
            "status",
            "current_period_start",
            "current_period_end",
            "cancel_at_period_end",
            "ended_on",
        ]


class StartSubscriptionSerializer(serializers.Serializer):
    customer = WorkspaceRelatedField(queryset=Customer.objects.all())
    plan = WorkspaceRelatedField(queryset=Plan.objects.all())


class CancelSubscriptionSerializer(serializers.Serializer):
    immediately = serializers.BooleanField(default=False)


class ChangePlanSerializer(serializers.Serializer):
    plan = WorkspaceRelatedField(queryset=Plan.objects.all())


class InvoiceLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = InvoiceLine
        fields = [
            "id",
            "description",
            "quantity",
            "unit_amount_minor",
            "amount_minor",
        ]


class EmailSerializer(serializers.ModelSerializer):
    class Meta:
        model = Email
        fields = ["id", "kind", "to", "status", "created_at", "sent_at"]


class RefundSerializer(serializers.ModelSerializer):
    class Meta:
        model = Refund
        fields = [
            "id",
            "amount_minor",
            "reason",
            "status",
            "provider_note",
            "created_at",
        ]
        read_only_fields = fields


class PaymentSerializer(serializers.ModelSerializer):
    refunds = RefundSerializer(many=True)
    refundable_minor = serializers.SerializerMethodField()

    class Meta:
        model = Payment
        fields = [
            "id",
            "method",
            "status",
            "reference",
            "amount_minor",
            "fee_minor",
            "is_extra",
            "paid_at",
            "refundable_minor",
            "refunds",
        ]
        read_only_fields = fields

    def get_refundable_minor(self, payment) -> int:
        """Add up refunds that are already loaded.

        A list of invoices then needs no extra queries.
        """
        if (
            payment.method != Payment.Method.PAYSTACK
            or payment.status != Payment.Status.SUCCEEDED
        ):
            return 0
        live = (
            r.amount_minor
            for r in payment.refunds.all()
            if r.status != Refund.Status.FAILED
        )
        return payment.amount_minor - sum(live)


class RequestRefundSerializer(serializers.Serializer):
    payment = serializers.UUIDField()
    request_id = serializers.UUIDField(
        help_text="Make a new one for each refund, and repeat it on a retry."
    )
    amount_minor = serializers.IntegerField(
        min_value=1, max_value=MAX_AMOUNT_MINOR
    )
    reason = serializers.CharField(max_length=200)


class InvoiceSerializer(serializers.ModelSerializer):
    number = serializers.CharField(source="label")
    lines = InvoiceLineSerializer(many=True)
    emails = EmailSerializer(many=True)
    payments = PaymentSerializer(many=True)
    refunded_minor = serializers.SerializerMethodField()
    pay_url = serializers.SerializerMethodField()
    is_overdue = serializers.SerializerMethodField()

    class Meta:
        model = Invoice
        fields = [
            "id",
            "number",
            "customer_name",
            "customer_email",
            "status",
            "is_overdue",
            "currency",
            "total_minor",
            "issued_on",
            "due_on",
            "paid_at",
            "lines",
            "emails",
            "payments",
            "refunded_minor",
            "pay_url",
        ]

    def get_is_overdue(self, invoice) -> bool:
        return (
            invoice.status == Invoice.Status.OPEN
            and invoice.due_on < timezone.localdate()
        )

    def get_refunded_minor(self, invoice) -> int:
        refunds = (
            refund
            for payment in invoice.payments.all()
            for refund in payment.refunds.all()
        )
        return sum(
            r.amount_minor
            for r in refunds
            if r.status == Refund.Status.PROCESSED
        )

    def get_pay_url(self, invoice) -> str | None:
        """Return the payment link to share with the customer.

        It is empty if the invoice cannot be paid online.
        """
        return pay_url(invoice) if can_pay_online(invoice) else None


class LedgerPostingSerializer(serializers.ModelSerializer):
    class Meta:
        model = LedgerPosting
        fields = ["account", "amount_minor"]
        read_only_fields = fields


class LedgerEntrySerializer(serializers.ModelSerializer):
    invoice = serializers.CharField(source="invoice.label")
    postings = LedgerPostingSerializer(many=True)

    class Meta:
        model = LedgerEntry
        fields = [
            "id",
            "kind",
            "invoice",
            "currency",
            "entry_date",
            "postings",
        ]
        read_only_fields = fields


class AccountBalanceSerializer(serializers.Serializer):
    currency = serializers.CharField(source="entry__currency")
    account = serializers.ChoiceField(choices=Account)
    balance_minor = serializers.IntegerField()


class RevenueMonthSerializer(serializers.Serializer):
    month = serializers.DateField()
    opening_minor = serializers.IntegerField()
    new_minor = serializers.IntegerField()
    returning_minor = serializers.IntegerField()
    increased_minor = serializers.IntegerField()
    decreased_minor = serializers.IntegerField(help_text="Zero or negative.")
    lost_minor = serializers.IntegerField(help_text="Zero or negative.")
    closing_minor = serializers.IntegerField()
    customers_opening = serializers.IntegerField()
    customers_gained = serializers.IntegerField()
    customers_lost = serializers.IntegerField()
    customers_closing = serializers.IntegerField()
    lost_percent = serializers.FloatField(
        allow_null=True, help_text="Customers lost, of those at the start."
    )
    received_minor = serializers.IntegerField(
        help_text="Payments less refunds."
    )


class RevenuePlanSerializer(serializers.Serializer):
    plan = serializers.CharField()
    customers = serializers.IntegerField()
    monthly_minor = serializers.IntegerField()


class RevenueCurrencySerializer(serializers.Serializer):
    currency = serializers.CharField()
    months = RevenueMonthSerializer(many=True)
    plans = RevenuePlanSerializer(many=True)


class RevenueSerializer(serializers.Serializer):
    as_of = serializers.DateField()
    currencies = RevenueCurrencySerializer(many=True)
