from django.db import IntegrityError, transaction
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.filters import SearchFilter
from rest_framework.response import Response

from workspaces.access import WorkspaceMixin
from workspaces.services import record

from .models import Customer, Plan
from .serializers import CustomerSerializer, PlanSerializer

STATUS_PARAMETER = OpenApiParameter("status", enum=["active", "archived", "all"], default="active")


@extend_schema_view(list=extend_schema(parameters=[STATUS_PARAMETER]))
class WorkspaceRecordViewSet(
    WorkspaceMixin,
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """List, create, read, change, archive and restore. There is deliberately no delete."""

    http_method_names = ["get", "post", "patch", "head", "options"]
    filter_backends = [SearchFilter]
    duplicate_error = {}

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.action != "list":
            return queryset
        status = self.request.query_params.get("status", "active")
        if status == "all":
            return queryset
        return queryset.archived() if status == "archived" else queryset.active()

    @property
    def label(self):
        return self.queryset.model._meta.model_name

    def save_and_record(self, change, verb):
        """Run a change and its activity entry together, and turn a duplicate into a readable error."""
        try:
            with transaction.atomic():
                instance = change()
                if instance is not None:
                    record(self.workspace, self.request.user, f"{self.label}.{verb}", instance)
        except IntegrityError as error:
            constraint = getattr(getattr(error.__cause__, "diag", None), "constraint_name", None)
            if constraint in self.duplicate_error:
                raise ValidationError(self.duplicate_error[constraint]) from error
            raise

    def perform_create(self, serializer):
        self.save_and_record(lambda: serializer.save(workspace=self.workspace), "created")

    def perform_update(self, serializer):
        self.save_and_record(serializer.save, "updated")

    def _set_archived(self, archived):
        instance = self.get_object()
        self.save_and_record(
            lambda: instance if instance.set_archived(archived) else None,
            "archived" if archived else "restored",
        )
        return Response(self.get_serializer(instance).data)

    @extend_schema(request=None)
    @action(detail=True, methods=["post"])
    def archive(self, request, **kwargs):
        return self._set_archived(True)

    @extend_schema(request=None)
    @action(detail=True, methods=["post"])
    def restore(self, request, **kwargs):
        return self._set_archived(False)


class CustomerViewSet(WorkspaceRecordViewSet):
    queryset = Customer.objects.all()
    serializer_class = CustomerSerializer
    search_fields = ["name", "email", "company"]
    duplicate_error = {
        "customer_email_unique_in_workspace": {"email": ["Another customer already uses this email."]}
    }


class PlanViewSet(WorkspaceRecordViewSet):
    queryset = Plan.objects.all()
    serializer_class = PlanSerializer
    search_fields = ["name", "description"]
    duplicate_error = {
        "active_plan_name_unique_in_workspace": {"name": ["Another active plan already has this name."]}
    }
