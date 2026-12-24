from rest_framework import serializers

from .models import Customer, Plan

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
