from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.db import IntegrityError, transaction
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import (
    NotFound,
    PermissionDenied,
    ValidationError,
)
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from workspaces.demo import VISITOR_EMAIL, demo_visitor
from workspaces.services import create_workspace

from .models import User
from .serializers import (
    RegisterSerializer,
    SessionSerializer,
    SignInSerializer,
)


def sign_in(request, user):
    """Sign someone in without a password check.

    For accounts we trust here, such as one created a moment ago.
    """
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")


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
        "is_demo": (
            settings.DEMO_ENABLED and signed_in and user.email == VISITOR_EMAIL
        ),
        "demo_available": settings.DEMO_ENABLED,
        "registration_open": settings.REGISTRATION_OPEN,
    }
    return Response(SessionSerializer(data).data, status=status_code)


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
class SignInView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "sign_in"

    @extend_schema(request=SignInSerializer, responses=SessionSerializer)
    def post(self, request):
        form = SignInSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        user = authenticate(
            request,
            email=form.validated_data["email"].lower(),
            password=form.validated_data["password"],
        )
        if user is None:
            raise ValidationError(
                {"detail": "The email or password is not correct."}
            )
        login(request, user)
        return session_response(user)


@method_decorator(csrf_protect, name="dispatch")
class RegisterView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "register"

    @extend_schema(
        request=RegisterSerializer, responses={201: SessionSerializer}
    )
    def post(self, request):
        if not settings.REGISTRATION_OPEN:
            raise PermissionDenied("Registration is closed on this site.")
        form = RegisterSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        try:
            with transaction.atomic():
                user = User.objects.create_user(
                    data["email"], data["password"], name=data["name"]
                )
                create_workspace(name=data["workspace_name"], owner=user)
        except IntegrityError as error:
            # Two requests with the same email can both pass validation.
            # The database stops the second.
            raise ValidationError(
                {"email": ["An account with this email already exists."]}
            ) from error
        sign_in(request, user)
        return session_response(user, status.HTTP_201_CREATED)


@method_decorator(csrf_protect, name="dispatch")
class DemoSignInView(APIView):
    """Enter the demo workspace with one click.

    The account can only look.
    """

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "demo"

    @extend_schema(request=None, responses=SessionSerializer)
    def post(self, request):
        user = demo_visitor() if settings.DEMO_ENABLED else None
        if user is None:
            raise NotFound("The demo is not available.")
        sign_in(request, user)
        return session_response(user)


class SignOutView(APIView):
    @extend_schema(request=None, responses={204: None})
    def post(self, request):
        logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)
