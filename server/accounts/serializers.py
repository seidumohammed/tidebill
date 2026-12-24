from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from workspaces.models import Membership

from .models import User


def check_password(email, *, name, password):
    try:
        validate_password(password, User(email=email, name=name))
    except DjangoValidationError as error:
        raise serializers.ValidationError(
            {"password": error.messages}
        ) from error


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "email", "name"]


class SessionWorkspaceSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="workspace.name")
    slug = serializers.CharField(source="workspace.slug")

    class Meta:
        model = Membership
        fields = ["name", "slug", "role"]


class SessionSerializer(serializers.Serializer):
    user = UserSerializer(allow_null=True)
    workspaces = SessionWorkspaceSerializer(many=True)
    is_demo = serializers.BooleanField()
    demo_available = serializers.BooleanField()
    registration_open = serializers.BooleanField()


class SignInSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(trim_whitespace=False)


class RegisterSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    email = serializers.EmailField()
    password = serializers.CharField(trim_whitespace=False, max_length=128)
    workspace_name = serializers.CharField(max_length=80)

    def validate_email(self, value):
        value = value.lower()
        if User.objects.filter(email=value).exists():
            raise serializers.ValidationError(
                "An account with this email already exists."
            )
        return value

    def validate(self, data):
        check_password(
            data["email"], name=data["name"], password=data["password"]
        )
        return data
