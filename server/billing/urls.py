from rest_framework.routers import SimpleRouter

from .views import CustomerViewSet, InvoiceViewSet, PlanViewSet, SubscriptionViewSet

router = SimpleRouter()
router.register("customers", CustomerViewSet, basename="customer")
router.register("plans", PlanViewSet, basename="plan")
router.register("subscriptions", SubscriptionViewSet, basename="subscription")
router.register("invoices", InvoiceViewSet, basename="invoice")
urlpatterns = router.urls
