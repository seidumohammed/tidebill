"""The one place that decides who can reach a workspace.

Every workspace view uses one of these mixins.

A person signs in and is let in through their membership. A program
sends an API key, which belongs to one workspace and can read, or read
and write. Programs never manage the team or the keys.
"""

from datetime import timedelta

from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework.authentication import (
    BaseAuthentication,
    SessionAuthentication,
    get_authorization_header,
)
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import (
    SAFE_METHODS,
    BasePermission,
    IsAuthenticated,
)
from rest_framework.throttling import ScopedRateThrottle, SimpleRateThrottle

from .models import ApiKey, Membership
from .team import hash_key


class KeyHolder:
    """Stands in for the user when a program makes the request.

    Its name appears in the activity list.
    """

    is_authenticated = True
    is_active = True

    def __init__(self, api_key):
        self.pk = f"api-key-{api_key.pk}"  # Rate limits count by this.
        self.name = f"{api_key.name} (API key)"


class KeyAccess:
    """What a key may do, in the shape of a membership."""

    is_owner = False

    def __init__(self, api_key):
        self.workspace = api_key.workspace
        self.can_edit = api_key.can_write


class ApiKeyAuthentication(BaseAuthentication):
    """Reads "Authorization:

    Bearer tbk_...". Browsers never add this by themselves, so CSRF
    cannot occur.
    """

    def authenticate_header(self, request):
        return "Bearer"

    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if not parts or parts[0].lower() != b"bearer":
            # A person. The next class checks their session.
            return None
        key = parts[1].decode("latin-1") if len(parts) == 2 else ""
        api_key = (
            ApiKey.objects.select_related("workspace")
            .filter(
                key_hash=hash_key(key),
                revoked_at=None,
                created_by__is_active=True,
            )
            .first()
        )
        if api_key is None:
            raise AuthenticationFailed("This API key is not valid.")
        now = timezone.now()
        stale = Q(last_used_at=None) | Q(
            last_used_at__lt=now - timedelta(minutes=1)
        )
        ApiKey.objects.filter(stale, pk=api_key.pk).update(
            last_used_at=now
        )  # At most one write a minute.
        return KeyHolder(api_key), api_key


class ApiKeyScheme(OpenApiAuthenticationExtension):
    target_class = ApiKeyAuthentication
    name = "apiKey"

    def get_security_definition(self, auto_schema):
        return {
            "type": "http",
            "scheme": "bearer",
            "description": "A key from the API keys page.",
        }


class ApiKeyRateThrottle(SimpleRateThrottle):
    """Each key has its own limit.

    People using the site are not counted.
    """

    scope = "api_key"

    def get_cache_key(self, request, view):
        if not isinstance(request.auth, ApiKey):
            return None
        return self.cache_format % {
            "scope": self.scope,
            "ident": request.user.pk,
        }


class CanEditWorkspace(BasePermission):
    message = "Your access lets you view this workspace but not change it."

    def has_permission(self, request, view):
        return request.method in SAFE_METHODS or view.membership.can_edit


class IsOwner(BasePermission):
    message = "Only an owner can do this."

    def has_permission(self, request, view):
        return view.membership.is_owner


class WorkspaceMixin:
    authentication_classes = [ApiKeyAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated, CanEditWorkspace]
    # Views that name a throttle_scope get that limit as well. Without
    # one, ScopedRateThrottle does nothing.
    throttle_classes = [ApiKeyRateThrottle, ScopedRateThrottle]
    membership = None

    def perform_authentication(self, request):
        """Find the membership before permissions are checked.

        The checks can then rely on self.membership.
        """
        super().perform_authentication(request)
        slug = self.kwargs["workspace_slug"]
        if isinstance(request.auth, ApiKey):
            if request.auth.workspace.slug == slug:
                self.membership = KeyAccess(request.auth)
        elif request.user.is_authenticated:
            self.membership = (
                Membership.objects.select_related("workspace")
                .filter(user=request.user, workspace__slug=slug)
                .first()
            )
        else:
            return  # IsAuthenticated rejects the request next.
        if self.membership is None:
            raise Http404

    @property
    def workspace(self):
        return self.membership.workspace

    def get_queryset(self):
        queryset = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return queryset.none()
        return queryset.filter(workspace=self.workspace)


class OwnerMixin(WorkspaceMixin):
    """For owners signed in to the site.

    API keys are not accepted at all.
    """

    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated, IsOwner]
