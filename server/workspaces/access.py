"""The one place that decides who can reach a workspace. Every workspace view uses this mixin."""

from django.http import Http404
from rest_framework.permissions import SAFE_METHODS, BasePermission, IsAuthenticated

from .models import Membership


class CanEditWorkspace(BasePermission):
    message = "Your role lets you view this workspace but not change it."

    def has_permission(self, request, view):
        return request.method in SAFE_METHODS or view.membership.can_edit


class WorkspaceMixin:
    permission_classes = [IsAuthenticated, CanEditWorkspace]
    membership = None

    def perform_authentication(self, request):
        """Runs before the permission checks, so they can rely on self.membership."""
        super().perform_authentication(request)
        if not request.user.is_authenticated:
            return  # IsAuthenticated rejects the request next.
        self.membership = (
            Membership.objects.select_related("workspace")
            .filter(user=request.user, workspace__slug=self.kwargs["workspace_slug"])
            .first()
        )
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
