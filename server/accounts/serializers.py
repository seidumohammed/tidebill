import re

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from workspaces.models import Membership

from .models import User

LINK = re.compile(r"://|\bwww\.", re.IGNORECASE)


def check_password(email, *, name, password):
    try:
        validate_password(password, User(email=email, name=name))
    except DjangoValidationError as error:
        raise serializers.ValidationError(
            {"password": error.messages}
        ) from error


def no_links(value):
    """These names appear in emails to people who never signed up.

    A web address in one would let a stranger send links through us.
    """
    if LINK.search(value):
        raise serializers.ValidationError("Leave out web addresses.")


class PasswordField(serializers.CharField):
    def __init__(self, **options):
        super().__init__(trim_whitespace=False, max_length=128, **options)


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
    registration_open = serializers.BooleanField()
    contact_email = serializers.CharField(allow_blank=True)


class SignInSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = PasswordField()


class EmailSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)

    def validate_email(self, value):
        return value.lower()


class LinkSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=["sign_up", "reset"])
    token = serializers.CharField(max_length=600)


class LinkOwnerSerializer(serializers.Serializer):
    email = serializers.EmailField()


class RegisterSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=600)
    name = serializers.CharField(max_length=120, validators=[no_links])
    password = PasswordField()
    workspace_name = serializers.CharField(
        max_length=80, validators=[no_links]
    )


class ResetPasswordSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=600)
    password = PasswordField()


class ProfileSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120, validators=[no_links])


class ChangePasswordSerializer(serializers.Serializer):
    current_password = PasswordField()
    password = PasswordField()


class ConfirmSerializer(serializers.Serializer):
    current_password = PasswordField()


class NewWorkspaceSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=80, validators=[no_links])
