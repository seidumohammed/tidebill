from django.db import IntegrityError
from django.db.models import Count, Q, Sum
from django.http import Http404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import GenericAPIView, ListAPIView
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from accounts.models import User
from accounts.serializers import SessionSerializer, check_password
from accounts.throttles import ConfirmThrottle
from accounts.views import confirm_password, session_response, sign_in
from config.errors import ConflictError

from . import team
from .access import OwnerMixin, WorkspaceMixin
from .closing import close_workspace
from .models import ApiKey, Invitation, Membership
from .serializers import (
    AcceptInvitationSerializer,
    ApiKeySerializer,
    ChangeRoleSerializer,
    CloseWorkspaceSerializer,
    InvitationSerializer,
    MemberSerializer,
    NewApiKeySerializer,
    OpenInvitationSerializer,
    OverviewSerializer,
)


class OverviewView(WorkspaceMixin, APIView):
    @extend_schema(responses=OverviewSerializer)
    def get(self, request, workspace_slug):
        customers = self.workspace.customers.aggregate(
            active=Count("id", filter=Q(archived_at=None)),
            archived=Count("id", filter=~Q(archived_at=None)),
        )
        data = {
            "active_customers": customers["active"],
            "archived_customers": customers["archived"],
            "active_plans": (
                self.workspace.plans.filter(archived_at=None).count()
            ),
            "live_subscriptions": (
                self.workspace.subscriptions.exclude(
                    status="cancelled"
                ).count()
            ),
            # Different currencies are never added together.
            "amounts_due": (
                self.workspace.invoices.filter(status="open")
                .values("currency")
                .annotate(invoices=Count("id"), total_minor=Sum("total_minor"))
                .order_by("currency")
            ),
            "recent_activity": self.workspace.activity.all()[:8],
        }
        return Response(OverviewSerializer(data).data)


class MemberListView(WorkspaceMixin, ListAPIView):
    queryset = Membership.objects.select_related("user").order_by(
        "user__name", "id"
    )
    serializer_class = MemberSerializer


class TeamErrorMixin:
    def handle_exception(self, exc):
        if isinstance(exc, team.TeamError):
            exc = ConflictError(str(exc))
        return super().handle_exception(exc)


class CloseView(TeamErrorMixin, OwnerMixin, APIView):
    throttle_classes = [ConfirmThrottle]

    @extend_schema(
        request=CloseWorkspaceSerializer, responses=SessionSerializer
    )
    def post(self, request, **kwargs):
        """Delete the business and all its records, for everyone."""
        form = CloseWorkspaceSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        if form.validated_data["name"] != self.workspace.name.strip():
            raise ValidationError(
                {"name": ["This is not the name of the business."]}
            )
        confirm_password(request, form.validated_data["current_password"])
        close_workspace(self.workspace, actor=request.user)
        return session_response(request.user)


class MemberView(TeamErrorMixin, OwnerMixin, GenericAPIView):
    queryset = Membership.objects.select_related("user", "workspace")
    serializer_class = MemberSerializer
    http_method_names = ["patch", "delete", "options"]

    @extend_schema(request=ChangeRoleSerializer, responses=MemberSerializer)
    def patch(self, request, **kwargs):
        member = self.get_object()
        form = ChangeRoleSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        member = team.change_role(
            member, form.validated_data["role"], actor=request.user
        )
        return Response(self.get_serializer(member).data)

    def delete(self, request, **kwargs):
        team.remove_member(self.get_object(), actor=request.user)
        return Response(status=204)


class InvitationListView(TeamErrorMixin, OwnerMixin, ListAPIView):
    """Invitations that can still be accepted."""

    queryset = Invitation.objects.filter(accepted_at=None, revoked_at=None)
    serializer_class = InvitationSerializer

    def get_queryset(self):
        return super().get_queryset().filter(expires_at__gt=timezone.now())

    def get_throttles(self):
        self.throttle_scope = (
            "invite" if self.request.method == "POST" else None
        )
        return super().get_throttles()

    @extend_schema(responses={201: InvitationSerializer})
    def post(self, request, **kwargs):
        form = self.get_serializer(data=request.data)
        form.is_valid(raise_exception=True)
        invitation = team.invite(
            self.workspace, **form.validated_data, actor=request.user
        )
        return Response(self.get_serializer(invitation).data, status=201)


class InvitationView(TeamErrorMixin, OwnerMixin, GenericAPIView):
    queryset = Invitation.objects.select_related("workspace")
    serializer_class = InvitationSerializer

    def delete(self, request, **kwargs):
        team.withdraw_invitation(self.get_object(), actor=request.user)
        return Response(status=204)


class ApiKeyListView(TeamErrorMixin, OwnerMixin, ListAPIView):
    queryset = ApiKey.objects.all()
    serializer_class = ApiKeySerializer

    @extend_schema(
        request=ApiKeySerializer, responses={201: NewApiKeySerializer}
    )
    def post(self, request, **kwargs):
        """The key is in this answer only. It cannot be shown again."""
        form = self.get_serializer(data=request.data)
        form.is_valid(raise_exception=True)
        saved, key = team.create_api_key(
            self.workspace,
            name=form.validated_data["name"],
            can_write=form.validated_data.get("can_write", False),
            actor=request.user,
        )
        saved.key = key
        return Response(
            NewApiKeySerializer(saved).data,
            status=201,
            headers={"Cache-Control": "private, no-store"},
        )


class ApiKeyRevokeView(TeamErrorMixin, OwnerMixin, GenericAPIView):
    queryset = ApiKey.objects.select_related("workspace")
    serializer_class = ApiKeySerializer

    @extend_schema(request=None)
    def post(self, request, **kwargs):
        return Response(
            self.get_serializer(
                team.revoke_api_key(self.get_object(), actor=request.user)
            ).data
        )


@method_decorator(
    csrf_protect, name="dispatch"
)  # DRF checks CSRF only for people who are signed in.
class OpenInvitationView(TeamErrorMixin, APIView):
    """The page behind the link in an invitation email."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "invitation"

    def invitation(self):
        invitation = team.invitation_from_token(self.kwargs["token"])
        if invitation is None:
            raise Http404
        invitation.has_account = User.objects.filter(
            email=invitation.email
        ).exists()
        return invitation

    @extend_schema(responses=OpenInvitationSerializer)
    def get(self, request, token):
        return Response(OpenInvitationSerializer(self.invitation()).data)

    @extend_schema(
        request=AcceptInvitationSerializer, responses=SessionSerializer
    )
    def post(self, request, token):
        """Join the workspace.

        Works while registration is closed, because an owner chose this
        person.
        """
        invitation = self.invitation()
        if request.user.is_authenticated:
            team.accept_invitation(invitation, user=request.user)
            return session_response(request.user)
        if invitation.has_account:
            raise PermissionDenied(
                "You already have an account. Sign in to accept."
            )
        form = AcceptInvitationSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        missing = [
            field
            for field in ("name", "password")
            if not form.validated_data.get(field)
        ]
        if missing:
            raise ValidationError(
                {field: ["This field is required."] for field in missing}
            )
        check_password(invitation.email, **form.validated_data)
        try:
            user = team.accept_invitation(invitation, **form.validated_data)
        except (
            IntegrityError
            # The same person created their account a moment ago.
        ) as error:
            raise ConflictError(
                "You already have an account. Sign in to accept."
            ) from error
        sign_in(request, user)
        return session_response(user)
