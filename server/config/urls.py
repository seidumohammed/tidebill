from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.decorators.csp import csp_override
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from billing import public
from workspaces.views import OpenInvitationView

from . import views

urlpatterns = [
    path("healthz", views.health, name="health"),
    path("api/auth/", include("accounts.urls")),
    path("api/workspaces/<slug:workspace_slug>/", include("workspaces.urls")),
    path("api/workspaces/<slug:workspace_slug>/", include("billing.urls")),
    path(
        "api/invitations/<str:token>/",
        OpenInvitationView.as_view(),
        name="open-invitation",
    ),
    path("api/pay/<str:token>/", public.PayView.as_view(), name="pay"),
    path(
        "api/pay/<str:token>/checkout/",
        public.PayCheckoutView.as_view(),
        name="pay-checkout",
    ),
    path(
        "api/pay/<str:token>/check/",
        public.PayCheckView.as_view(),
        name="pay-check",
    ),
    path(
        "api/webhooks/paystack/",
        public.paystack_webhook,
        name="paystack-webhook",
    ),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    # This page loads its viewer from a public CDN, which the site-wide
    # script rules would block.
    path(
        "api/docs/",
        csp_override({})(SpectacularSwaggerView.as_view(url_name="schema")),
        name="docs",
    ),
]
if settings.ADMIN_ENABLED:
    urlpatterns.append(path("admin/", admin.site.urls))

# Any other address belongs to the React interface, which decides what
# to show.
urlpatterns.append(
    re_path(
        r"^(?!api/|admin/|static/|assets/)", views.interface, name="interface"
    )
)
