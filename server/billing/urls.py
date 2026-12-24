from django.urls import path
from rest_framework.routers import SimpleRouter

from .views import (
    CustomerViewSet,
    InvoiceViewSet,
    LedgerViewSet,
    PlanViewSet,
    RevenueExportView,
    RevenueView,
    SubscriptionViewSet,
)

router = SimpleRouter()
router.register("customers", CustomerViewSet, basename="customer")
router.register("plans", PlanViewSet, basename="plan")
router.register("subscriptions", SubscriptionViewSet, basename="subscription")
router.register("invoices", InvoiceViewSet, basename="invoice")
router.register("ledger", LedgerViewSet, basename="ledger")
urlpatterns = [
    path("revenue/", RevenueView.as_view(), name="revenue"),
    path(
        "revenue/export/", RevenueExportView.as_view(), name="revenue-export"
    ),
    *router.urls,
]
