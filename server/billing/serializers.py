from django.utils import timezone
from rest_framework import serializers

from .models import Customer, Email, Invoice, InvoiceLine, Plan, Subscription

MAX_AMOUNT_MINOR = 100_000_000_00


class CustomerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Customer
        fields = ["id", "name", "email", "company", "notes", "created_at", "archived_at"]
        read_only_fields = ["archived_at"]

    def validate_email(self, value):
        return value.lower()


class PlanSerializer(serializers.ModelSerializer):
    PRICE_FIELDS = ("amount_minor", "currency", "interval")

    amount_minor = serializers.IntegerField(min_value=1, max_value=MAX_AMOUNT_MINOR)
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
            changed = [f for f in self.PRICE_FIELDS if f in data and data[f] != getattr(self.instance, f)]
            if changed:
                message = "A plan's price cannot change. Archive this plan and create a new one."
                raise serializers.ValidationError({field: [message] for field in changed})
        return data


class WorkspaceRelatedField(serializers.PrimaryKeyRelatedField):
    """Accepts only records in the workspace being used. Anyone else's looks like it does not exist."""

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
        fields = ["id", "description", "quantity", "unit_amount_minor", "amount_minor"]


class EmailSerializer(serializers.ModelSerializer):
    class Meta:
        model = Email
        fields = ["id", "kind", "to", "status", "created_at", "sent_at"]


class InvoiceSerializer(serializers.ModelSerializer):
    number = serializers.CharField(source="label")
    lines = InvoiceLineSerializer(many=True)
    emails = EmailSerializer(many=True)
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
        ]

    def get_is_overdue(self, invoice) -> bool:
        return invoice.status == Invoice.Status.OPEN and invoice.due_on < timezone.localdate()
