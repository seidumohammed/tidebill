from django.conf import settings
from django.contrib.auth import (
    authenticate,
    login,
    logout,
    update_session_auth_hash,
)
from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from billing.emails import queue_account_email
from billing.models import Email
from config.errors import ConflictError
from workspaces.closing import delete_account
from workspaces.models import Role
from workspaces.services import create_workspace
from workspaces.team import TeamError

from . import links
from .models import User
from .serializers import (
    ChangePasswordSerializer,
    ConfirmSerializer,
    EmailSerializer,
    LinkOwnerSerializer,
    LinkSerializer,
    NewWorkspaceSerializer,
    ProfileSerializer,
    RegisterSerializer,
    ResetPasswordSerializer,
    SessionSerializer,
    SignInSerializer,
    check_password,
)
from .throttles import ConfirmThrottle, EachAccountThrottle

MAX_OWNED = 5
OLD_LINK = "This link is no longer valid. Ask for a new one."


def sign_in(request, user):
    """Sign someone in without a password check.

    For accounts we trust here, such as one created a moment ago.
    """
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")


def registration_open():
    """Say whether strangers can make an account.

    Signing up depends on an email, and the privacy page promises a way
    to reach whoever runs the site, so both must be set up first.
    """
    return bool(
        settings.REGISTRATION_OPEN
        and "default" in settings.MAILERS
        and settings.CONTACT_EMAIL
    )


def need_open_registration():
    if not registration_open():
        raise PermissionDenied("Registration is closed on this site.")


def session_response(user, status_code=status.HTTP_200_OK):
    signed_in = user.is_authenticated
    data = {
        "user": user if signed_in else None,
        "workspaces": (
            user.memberships.select_related("workspace").order_by(
                "workspace__name"
            )
            if signed_in
            else []
        ),
        "registration_open": registration_open(),
        "contact_email": settings.CONTACT_EMAIL,
    }
    return Response(SessionSerializer(data).data, status=status_code)


def read(serializer, request):
    form = serializer(data=request.data)
    form.is_valid(raise_exception=True)
    return form.validated_data


@method_decorator(ensure_csrf_cookie, name="dispatch")
class SessionView(APIView):
    """Who is signed in. Also hands the browser its CSRF cookie."""

    permission_classes = [AllowAny]

    @extend_schema(responses=SessionSerializer)
    def get(self, request):
        return session_response(request.user)


# DRF only checks CSRF for signed-in users, so the views used before
# sign-in check it themselves.
@method_decorator(csrf_protect, name="dispatch")
class PublicView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]


class SignInView(PublicView):
    throttle_classes = [ScopedRateThrottle, EachAccountThrottle]
    throttle_scope = "sign_in"

    @extend_schema(request=SignInSerializer, responses=SessionSerializer)
    def post(self, request):
        data = read(SignInSerializer, request)
        user = authenticate(
            request,
            email=data["email"].lower(),
            password=data["password"],
        )
        if user is None:
            raise ValidationError(
                {"detail": "The email or password is not correct."}
            )
        login(request, user)
        return session_response(user)


class SignUpView(PublicView):
    """The first step: send a link to the address.

    The answer is the same whether or not the address has an account.
    Otherwise anyone could find out who uses Tidebill.
    """

    throttle_scope = "sign_up"

    @extend_schema(request=EmailSerializer, responses={202: None})
    def post(self, request):
        need_open_registration()
        email = read(EmailSerializer, request)["email"]
        queue_account_email(Email.Kind.SIGN_UP, to=email)
        return Response(status=status.HTTP_202_ACCEPTED)


class ForgotPasswordView(PublicView):
    """Send a link to choose a new password.

    The answer never says whether the account exists.
    """

    throttle_scope = "forgot_password"

    @extend_schema(request=EmailSerializer, responses={202: None})
    def post(self, request):
        email = read(EmailSerializer, request)["email"]
        queue_account_email(Email.Kind.RESET, to=email)
        return Response(status=status.HTTP_202_ACCEPTED)


class CheckLinkView(PublicView):
    """Whose link this is, so an old one is noticed before typing."""

    throttle_scope = "link"

    @extend_schema(request=LinkSerializer, responses=LinkOwnerSerializer)
    def post(self, request):
        data = read(LinkSerializer, request)
        if data["kind"] == "sign_up":
            email = links.email_from_sign_up(data["token"])
            if User.objects.filter(email=email).exists():
                email = None  # The link was used.
        else:
            user = links.user_from_reset(data["token"])
            email = user.email if user else None
        if email is None:
            raise Http404
        return Response(LinkOwnerSerializer({"email": email}).data)


class RegisterView(PublicView):
    """The second step: the account, for whoever opened the link."""

    throttle_scope = "link"

    @extend_schema(
        request=RegisterSerializer, responses={201: SessionSerializer}
    )
    def post(self, request):
        need_open_registration()
        data = read(RegisterSerializer, request)
        email = links.email_from_sign_up(data["token"])
        if email is None:
            raise ConflictError(OLD_LINK)
        check_password(email, name=data["name"], password=data["password"])
        try:
            with transaction.atomic():
                user = User.objects.create_user(
                    email, data["password"], name=data["name"]
                )
                create_workspace(name=data["workspace_name"], owner=user)
        except IntegrityError as error:
            # The link was used already, perhaps by a double click.
            raise ConflictError(
                "You already have an account. Sign in instead."
            ) from error
        sign_in(request, user)
        return session_response(user, status.HTTP_201_CREATED)


class ResetPasswordView(PublicView):
    throttle_scope = "link"

    @extend_schema(
        request=ResetPasswordSerializer, responses=SessionSerializer
    )
    def post(self, request):
        """Every other place they are signed in is signed out."""
        data = read(ResetPasswordSerializer, request)
        with transaction.atomic():
            found = links.user_from_reset(data["token"])
            # Lock the account and look again, so that a link sent
            # twice at once works once.
            user = found and (
                User.objects.select_for_update().filter(pk=found.pk).first()
            )
            if not user or not links.user_from_reset(data["token"]):
                raise ConflictError(OLD_LINK)
            check_password(
                user.email, name=user.name, password=data["password"]
            )
            user.set_password(data["password"])
            user.save(update_fields=["password"])
        sign_in(request, user)
        return session_response(user)


class SignOutView(APIView):
    @extend_schema(request=None, responses={204: None})
    def post(self, request):
        logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


# The rest is for people who are signed in, about their own account.


def confirm_password(request, password):
    """Ask again before anything serious.

    Someone may have walked away from an open screen.
    """
    if not request.user.check_password(password):
        raise ValidationError(
            {"current_password": ["This is not your current password."]}
        )


class ProfileView(APIView):
    @extend_schema(request=ProfileSerializer, responses=SessionSerializer)
    def patch(self, request):
        request.user.name = read(ProfileSerializer, request)["name"]
        request.user.save(update_fields=["name"])
        return session_response(request.user)


class ChangePasswordView(APIView):
    throttle_classes = [ConfirmThrottle]

    @extend_schema(request=ChangePasswordSerializer, responses={204: None})
    def post(self, request):
        """Every other place they are signed in is signed out."""
        data = read(ChangePasswordSerializer, request)
        confirm_password(request, data["current_password"])
        user = request.user
        check_password(user.email, name=user.name, password=data["password"])
        user.set_password(data["password"])
        user.save(update_fields=["password"])
        update_session_auth_hash(request, user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class DeleteAccountView(APIView):
    throttle_classes = [ConfirmThrottle]

    @extend_schema(request=ConfirmSerializer, responses={204: None})
    def post(self, request):
        data = read(ConfirmSerializer, request)
        confirm_password(request, data["current_password"])
        try:
            delete_account(request.user)
        except TeamError as error:
            raise ConflictError(str(error)) from error
        logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class NewWorkspaceView(APIView):
    """Another business for someone who already has an account."""

    @extend_schema(
        request=NewWorkspaceSerializer, responses={201: SessionSerializer}
    )
    def post(self, request):
        need_open_registration()
        name = read(NewWorkspaceSerializer, request)["name"]
        with transaction.atomic():
            # The lock makes two requests at once count in turn.
            user = User.objects.select_for_update(no_key=True).get(
                pk=request.user.pk
            )
            if user.memberships.filter(role=Role.OWNER).count() >= MAX_OWNED:
                raise ConflictError(
                    f"You can own up to {MAX_OWNED} businesses."
                )
            create_workspace(name=name, owner=user)
        return session_response(request.user, status.HTTP_201_CREATED)
