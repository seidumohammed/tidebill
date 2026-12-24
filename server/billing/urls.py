from rest_framework.routers import SimpleRouter

from .views import CustomerViewSet, PlanViewSet

router = SimpleRouter()
router.register("customers", CustomerViewSet, basename="customer")
router.register("plans", PlanViewSet, basename="plan")
urlpatterns = router.urls
