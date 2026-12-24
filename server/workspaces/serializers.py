from rest_framework import serializers

from .models import Activity, ApiKey, Invitation, Membership, Role
from .team import invitation_url


class ActivitySerializer(serializers.ModelSerializer):
    class Meta:
        model = Activity
        fields = ["id", "actor_name", "action", "subject", "created_at"]


class MemberSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="user.name")
    email = serializers.EmailField(source="user.email")

    class Meta:
        model = Membership
        fields = ["id", "name", "email", "role"]
        read_only_fields = ["id"]


class AmountDueSerializer(serializers.Serializer):
    currency = serializers.CharField()
    invoices = serializers.IntegerField()
    total_minor = serializers.IntegerField()


class OverviewSerializer(serializers.Serializer):
    active_customers = serializers.IntegerField()
    archived_customers = serializers.IntegerField()
    active_plans = serializers.IntegerField()
    live_subscriptions = serializers.IntegerField()
    amounts_due = AmountDueSerializer(many=True)
    recent_activity = ActivitySerializer(many=True)


class ChangeRoleSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=Role.choices)


class InvitationSerializer(serializers.ModelSerializer):
    link = serializers.SerializerMethodField(
        help_text="For passing on by hand if the email does not arrive."
    )

    class Meta:
        model = Invitation
        fields = [
            "id",
            "email",
            "role",
            "invited_by_name",
            "created_at",
            "expires_at",
            "link",
        ]
        read_only_fields = [
            "id",
            "invited_by_name",
            "created_at",
            "expires_at",
        ]

    def get_link(self, invitation) -> str:
        return invitation_url(invitation)


class OpenInvitationSerializer(serializers.Serializer):
    """What the person holding the link sees."""

    workspace = serializers.CharField(source="workspace.name")
    invited_by = serializers.CharField(source="invited_by_name")
    email = serializers.EmailField()
    role = serializers.ChoiceField(choices=Role.choices)
    has_account = serializers.BooleanField()


class AcceptInvitationSerializer(serializers.Serializer):
    """Needed only when the invited person has no account yet."""

    name = serializers.CharField(max_length=120, required=False)
    password = serializers.CharField(
        trim_whitespace=False, max_length=128, required=False
    )


class ApiKeySerializer(serializers.ModelSerializer):
    class Meta:
        model = ApiKey
        fields = [
            "id",
            "name",
            "prefix",
            "can_write",
            "created_by_name",
            "created_at",
            "last_used_at",
            "revoked_at",
        ]
        read_only_fields = [
            "id",
            "prefix",
            "created_by_name",
            "created_at",
            "last_used_at",
            "revoked_at",
        ]


class NewApiKeySerializer(ApiKeySerializer):
    key = serializers.CharField(read_only=True, help_text="Shown once.")

    class Meta(ApiKeySerializer.Meta):
        fields = [*ApiKeySerializer.Meta.fields, "key"]
