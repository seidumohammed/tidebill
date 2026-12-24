from rest_framework import serializers

from .models import Activity, Membership


class ActivitySerializer(serializers.ModelSerializer):
    actor_name = serializers.CharField(source="actor.name", default="Deleted user")

    class Meta:
        model = Activity
        fields = ["id", "actor_name", "action", "subject", "created_at"]


class MemberSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="user.name")
    email = serializers.EmailField(source="user.email")

    class Meta:
        model = Membership
        fields = ["id", "name", "email", "role"]


class OverviewSerializer(serializers.Serializer):
    active_customers = serializers.IntegerField()
    archived_customers = serializers.IntegerField()
    active_plans = serializers.IntegerField()
    recent_activity = ActivitySerializer(many=True)
