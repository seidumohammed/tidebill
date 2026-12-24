from django.db import IntegrityError, transaction
from django.http import Http404, HttpResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    extend_schema,
    extend_schema_view,
)
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.filters import SearchFilter
from rest_framework.response import Response
from rest_framework.views import APIView

from config.errors import ConflictError
from workspaces.access import WorkspaceMixin
from workspaces.services import record

from . import exports, ledger, payments, revenue, services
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
    RevenueSerializer,
    StartSubscriptionSerializer,
    SubscriptionSerializer,
)


class BillingErrorMixin:
    """Turn a broken billing rule into a 409 response.

    The interface can then show the reason.
    """

    def handle_exception(self, exc):
        if isinstance(exc, services.BillingError):
            exc = ConflictError(str(exc))
        return super().handle_exception(exc)


STATUS_PARAMETER = OpenApiParameter(
    "status", enum=["active", "archived", "all"], default="active"
)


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
    """List, create, read, change, archive and restore.

    There is deliberately no delete.
    """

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
        return (
            queryset.archived() if status == "archived" else queryset.active()
        )

    @property
    def label(self):
        return self.queryset.model._meta.model_name

    def save_and_record(self, change, verb):
        """Run a change and its activity entry together.

        A duplicate becomes a readable error.
        """
        try:
            with transaction.atomic():
                instance = change()
                if instance is not None:
                    record(
                        self.workspace,
                        self.request.user,
                        f"{self.label}.{verb}",
                        instance,
                    )
        except IntegrityError as error:
            constraint = getattr(
                getattr(error.__cause__, "diag", None), "constraint_name", None
            )
            if constraint in self.duplicate_error:
                raise ValidationError(
                    self.duplicate_error[constraint]
                ) from error
            raise

    def perform_create(self, serializer):
        self.save_and_record(
            lambda: serializer.save(workspace=self.workspace), "created"
        )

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
        "customer_email_unique_in_workspace": {
            "email": ["Another customer already uses this email."]
        }
    }

    @extend_schema(request=None)
    @action(detail=True, methods=["post"])
    @transaction.atomic
    def archive(self, request, **kwargs):
        # Starting a subscription takes the same lock, so the two cannot
        # overlap.
        customer = Customer.objects.select_for_update(no_key=True).get(
            pk=self.get_object().pk
        )
        if customer.subscriptions.exclude(
            status=Subscription.Status.CANCELLED
        ).exists():
            raise services.BillingError(
                "This customer has a live subscription. Cancel it first."
            )
        return super().archive(request, **kwargs)


class PlanViewSet(WorkspaceRecordViewSet):
    queryset = Plan.objects.all()
    serializer_class = PlanSerializer
    search_fields = ["name", "description"]
    duplicate_error = {
        "active_plan_name_unique_in_workspace": {
            "name": ["Another active plan already has this name."]
        }
    }


def status_parameter(*values, default):
    return OpenApiParameter("status", enum=[*values, "all"], default=default)


@extend_schema_view(
    list=extend_schema(
        parameters=[status_parameter("live", "cancelled", default="live")]
    )
)
class SubscriptionViewSet(
    BillingErrorMixin,
    WorkspaceMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    queryset = Subscription.objects.select_related(
        "customer", "plan", "scheduled_plan"
    )
    serializer_class = SubscriptionSerializer
    filter_backends = [SearchFilter]
    search_fields = ["customer__name", "customer__email", "plan__name"]

    def get_queryset(self):
        queryset = super().get_queryset()
        status = (
            self.request.query_params.get("status", "live")
            if self.action == "list"
            else "all"
        )
        if status == "all":
            return queryset
        cancelled = {"status": Subscription.Status.CANCELLED}
        return (
            queryset.filter(**cancelled)
            if status == "cancelled"
            else queryset.exclude(**cancelled)
        )

    def read(self, serializer_class):
        form = serializer_class(
            data=self.request.data, context=self.get_serializer_context()
        )
        form.is_valid(raise_exception=True)
        return form.validated_data

    def reply(self, subscription, status=200):
        return Response(self.get_serializer(subscription).data, status=status)

    @extend_schema(
        request=StartSubscriptionSerializer,
        responses={201: SubscriptionSerializer},
    )
    def create(self, request, **kwargs):
        data = self.read(StartSubscriptionSerializer)
        return self.reply(
            services.start_subscription(**data, actor=request.user), status=201
        )

    @extend_schema(request=CancelSubscriptionSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, **kwargs):
        data = self.read(CancelSubscriptionSerializer)
        return self.reply(
            services.cancel_subscription(
                self.get_object(), **data, actor=request.user
            )
        )

    @extend_schema(request=None)
    @action(detail=True, methods=["post"])
    def resume(self, request, **kwargs):
        return self.reply(
            services.resume_subscription(self.get_object(), actor=request.user)
        )

    @extend_schema(request=ChangePlanSerializer)
    @action(detail=True, methods=["post"], url_path="change-plan")
    def change_plan(self, request, **kwargs):
        plan = self.read(ChangePlanSerializer)["plan"]
        return self.reply(
            services.change_plan(self.get_object(), plan, actor=request.user)
        )


@extend_schema_view(
    list=extend_schema(
        parameters=[status_parameter("open", "paid", "void", default="all")]
    )
)
class InvoiceViewSet(
    BillingErrorMixin, WorkspaceMixin, viewsets.ReadOnlyModelViewSet
):
    """Show invoices, and mark them paid or voided.

    Billing creates them, and nobody can edit them.
    """

    queryset = Invoice.objects.select_related("workspace").prefetch_related(
        "lines", "emails", "payments__refunds"
    )
    serializer_class = InvoiceSerializer
    filter_backends = [SearchFilter]
    search_fields = ["customer_name", "customer_email"]
    throttle_scope = None  # Only sending email has a limit of its own.

    def get_queryset(self):
        queryset = super().get_queryset()
        status = (
            self.request.query_params.get("status", "all")
            if self.action == "list"
            else "all"
        )
        return (
            queryset.filter(status=status)
            if status in Invoice.Status.values
            else queryset
        )

    @extend_schema(responses={(200, "text/csv"): OpenApiTypes.STR})
    @action(detail=False, pagination_class=None)
    def export(self, request, **kwargs):
        """The invoices the same filters would list, as a CSV file."""
        invoices = (
            self.filter_queryset(super().get_queryset())
            .select_related(None)
            .prefetch_related(None)
        )
        status = request.query_params.get("status")
        if status in Invoice.Status.values:
            invoices = invoices.filter(status=status)
        rows = invoices.values_list(
            "number",
            "customer_name",
            "customer_email",
            "plan__name",
            "status",
            "currency",
            "total_minor",
            "issued_on",
            "due_on",
            "paid_at",
            "period_start",
            "period_end",
        )
        header = [
            "Invoice",
            "Customer",
            "Email",
            "Plan",
            "Status",
            "Currency",
            "Total",
            "Issued",
            "Due",
            "Paid",
            "Period starts",
            "Period ends",
        ]
        return exports.csv_response(
            f"invoices-{timezone.localdate()}.csv",
            header,
            (
                [
                    f"INV-{number:05}",
                    exports.text(name),
                    exports.text(email),
                    exports.text(plan),
                    state,
                ]
                + [
                    currency,
                    exports.amount(total),
                    issued,
                    due,
                    paid.date() if paid else "",
                    start,
                    end,
                ]
                for (
                    number,
                    name,
                    email,
                    plan,
                    state,
                    currency,
                    total,
                    issued,
                    due,
                    paid,
                    start,
                    end,
                ) in rows.iterator(chunk_size=1000)
            ),
        )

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
    @action(detail=True, methods=["post"], throttle_scope="send_email")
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
        payment = (
            self.get_object().payments.filter(pk=data.pop("payment")).first()
        )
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


class LedgerViewSet(
    WorkspaceMixin, mixins.ListModelMixin, viewsets.GenericViewSet
):
    queryset = LedgerEntry.objects.select_related("invoice").prefetch_related(
        "postings"
    )
    serializer_class = LedgerEntrySerializer

    @extend_schema(responses=AccountBalanceSerializer(many=True))
    @action(detail=False, pagination_class=None)
    def balances(self, request, **kwargs):
        return Response(
            AccountBalanceSerializer(
                ledger.balances(self.workspace), many=True
            ).data
        )


MONTHS_PARAMETER = OpenApiParameter(
    "months", int, enum=[6, 12, 24], default=12
)


class RevenueView(WorkspaceMixin, APIView):
    def report(self):
        text = self.request.query_params.get("months", "12")
        if text not in ("6", "12", "24"):
            raise ValidationError({"months": ["Choose 6, 12 or 24."]})
        return revenue.report(
            self.workspace, months=int(text), today=timezone.localdate()
        )

    @extend_schema(parameters=[MONTHS_PARAMETER], responses=RevenueSerializer)
    def get(self, request, **kwargs):
        """Recurring revenue for each month, and for each plan today."""
        return Response(RevenueSerializer(self.report()).data)


class RevenueExportView(RevenueView):
    @extend_schema(
        parameters=[MONTHS_PARAMETER],
        responses={(200, "text/csv"): OpenApiTypes.STR},
    )
    def get(self, request, **kwargs):
        """The monthly figures as a CSV file."""
        amounts = [
            "opening",
            "new",
            "returning",
            "increased",
            "decreased",
            "lost",
            "closing",
            "received",
        ]
        counts = [
            "customers_opening",
            "customers_gained",
            "customers_lost",
            "customers_closing",
        ]
        header = [
            "Month",
            "Currency",
            *(
                name.replace("_", " ").capitalize()
                for name in amounts + counts
            ),
        ]
        rows = (
            [f"{month['month']:%Y-%m}", section["currency"]]
            + [exports.amount(month[f"{name}_minor"]) for name in amounts]
            + [month[name] for name in counts]
            for section in self.report()["currencies"]
            for month in section["months"]
        )
        return exports.csv_response(
            f"revenue-{timezone.localdate()}.csv", header, rows
        )
