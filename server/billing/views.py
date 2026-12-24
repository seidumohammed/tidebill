from django.db import IntegrityError, transaction
from django.http import Http404, HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.filters import SearchFilter
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from workspaces.access import WorkspaceMixin
from workspaces.services import record

from . import ledger, payments, services
from .models import Customer, Invoice, LedgerEntry, Plan, Subscription
from .pdf import invoice_pdf
from .serializers import (
    AccountBalanceSerializer,
    CancelSubscriptionSerializer,
    ChangePlanSerializer,
    CustomerSerializer,
    InvoiceSerializer,
    LedgerEntrySerializer,
    PlanSerializer,
    RequestRefundSerializer,
    StartSubscriptionSerializer,
    SubscriptionSerializer,
)


class Conflict(APIException):
    status_code = 409
    default_code = "conflict"


class BillingErrorMixin:
    """Turns a broken billing rule into a 409 response that the interface can show."""

    def handle_exception(self, exc):
        if isinstance(exc, services.BillingError):
            exc = Conflict(str(exc))
        return super().handle_exception(exc)


STATUS_PARAMETER = OpenApiParameter("status", enum=["active", "archived", "all"], default="active")


@extend_schema_view(list=extend_schema(parameters=[STATUS_PARAMETER]))
class WorkspaceRecordViewSet(
    BillingErrorMixin,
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

    @extend_schema(request=None)
    @action(detail=True, methods=["post"])
    @transaction.atomic
    def archive(self, request, **kwargs):
        # Starting a subscription takes the same lock, so the two cannot overlap.
        customer = Customer.objects.select_for_update(no_key=True).get(pk=self.get_object().pk)
        if customer.subscriptions.exclude(status=Subscription.Status.CANCELLED).exists():
            raise services.BillingError("This customer has a live subscription. Cancel it first.")
        return super().archive(request, **kwargs)


class PlanViewSet(WorkspaceRecordViewSet):
    queryset = Plan.objects.all()
    serializer_class = PlanSerializer
    search_fields = ["name", "description"]
    duplicate_error = {
        "active_plan_name_unique_in_workspace": {"name": ["Another active plan already has this name."]}
    }


def status_parameter(*values, default):
    return OpenApiParameter("status", enum=[*values, "all"], default=default)


@extend_schema_view(list=extend_schema(parameters=[status_parameter("live", "cancelled", default="live")]))
class SubscriptionViewSet(
    BillingErrorMixin,
    WorkspaceMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    queryset = Subscription.objects.select_related("customer", "plan", "scheduled_plan")
    serializer_class = SubscriptionSerializer
    filter_backends = [SearchFilter]
    search_fields = ["customer__name", "customer__email", "plan__name"]

    def get_queryset(self):
        queryset = super().get_queryset()
        status = self.request.query_params.get("status", "live") if self.action == "list" else "all"
        if status == "all":
            return queryset
        cancelled = {"status": Subscription.Status.CANCELLED}
        return queryset.filter(**cancelled) if status == "cancelled" else queryset.exclude(**cancelled)

    def read(self, serializer_class):
        form = serializer_class(data=self.request.data, context=self.get_serializer_context())
        form.is_valid(raise_exception=True)
        return form.validated_data

    def reply(self, subscription, status=200):
        return Response(self.get_serializer(subscription).data, status=status)

    @extend_schema(request=StartSubscriptionSerializer, responses={201: SubscriptionSerializer})
    def create(self, request, **kwargs):
        data = self.read(StartSubscriptionSerializer)
        return self.reply(services.start_subscription(**data, actor=request.user), status=201)

    @extend_schema(request=CancelSubscriptionSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, **kwargs):
        data = self.read(CancelSubscriptionSerializer)
        return self.reply(services.cancel_subscription(self.get_object(), **data, actor=request.user))

    @extend_schema(request=None)
    @action(detail=True, methods=["post"])
    def resume(self, request, **kwargs):
        return self.reply(services.resume_subscription(self.get_object(), actor=request.user))

    @extend_schema(request=ChangePlanSerializer)
    @action(detail=True, methods=["post"], url_path="change-plan")
    def change_plan(self, request, **kwargs):
        plan = self.read(ChangePlanSerializer)["plan"]
        return self.reply(services.change_plan(self.get_object(), plan, actor=request.user))


@extend_schema_view(list=extend_schema(parameters=[status_parameter("open", "paid", "void", default="all")]))
class InvoiceViewSet(BillingErrorMixin, WorkspaceMixin, viewsets.ReadOnlyModelViewSet):
    """Invoices are created by billing and cannot be edited, only marked paid or voided."""

    queryset = Invoice.objects.select_related("workspace").prefetch_related(
        "lines", "emails", "payments__refunds"
    )
    serializer_class = InvoiceSerializer
    filter_backends = [SearchFilter]
    search_fields = ["customer_name", "customer_email"]
    throttle_scope = None  # Only sending email is limited.

    def get_queryset(self):
        queryset = super().get_queryset()
        status = self.request.query_params.get("status", "all") if self.action == "list" else "all"
        return queryset.filter(status=status) if status in Invoice.Status.values else queryset

    @extend_schema(request=None)
    @action(detail=True, methods=["post"], url_path="mark-paid")
    def mark_paid(self, request, **kwargs):
        services.mark_invoice_paid(self.get_object(), actor=request.user)
        return Response(self.get_serializer(self.get_object()).data)

    @extend_schema(request=None)
    @action(detail=True, methods=["post"])
    def void(self, request, **kwargs):
        services.void_invoice(self.get_object(), actor=request.user)
        return Response(self.get_serializer(self.get_object()).data)

    @extend_schema(request=None)
    @action(detail=True, methods=["post"], throttle_classes=[ScopedRateThrottle], throttle_scope="send_email")
    def send(self, request, **kwargs):
        """Email the invoice to the customer again."""
        services.send_invoice_copy(self.get_object(), actor=request.user)
        return Response(self.get_serializer(self.get_object()).data)

    @extend_schema(request=RequestRefundSerializer)
    @action(detail=True, methods=["post"])
    def refund(self, request, **kwargs):
        """Send back all or part of an online payment."""
        form = RequestRefundSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        data = dict(form.validated_data)
        payment = self.get_object().payments.filter(pk=data.pop("payment")).first()
        if payment is None:
            raise Http404
        payments.refund_payment(payment, **data, actor=request.user)
        return Response(self.get_serializer(self.get_object()).data)

    @extend_schema(responses={(200, "application/pdf"): OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"])
    def pdf(self, request, **kwargs):
        invoice = self.get_object()
        return HttpResponse(
            invoice_pdf(invoice),
            content_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="{invoice}.pdf"',
                "Cache-Control": "private, no-store",
            },
        )


class LedgerViewSet(WorkspaceMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    queryset = LedgerEntry.objects.select_related("invoice").prefetch_related("postings")
    serializer_class = LedgerEntrySerializer

    @extend_schema(responses=AccountBalanceSerializer(many=True))
    @action(detail=False, pagination_class=None)
    def balances(self, request, **kwargs):
        return Response(AccountBalanceSerializer(ledger.balances(self.workspace), many=True).data)
