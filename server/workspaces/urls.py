from django.urls import path

from . import views

urlpatterns = [
    path("close/", views.CloseView.as_view(), name="close-workspace"),
    path("overview/", views.OverviewView.as_view(), name="overview"),
    path("members/", views.MemberListView.as_view(), name="members"),
    path("members/<int:pk>/", views.MemberView.as_view(), name="member"),
    path(
        "invitations/", views.InvitationListView.as_view(), name="invitations"
    ),
    path(
        "invitations/<int:pk>/",
        views.InvitationView.as_view(),
        name="invitation",
    ),
    path("api-keys/", views.ApiKeyListView.as_view(), name="api-keys"),
    path(
        "api-keys/<int:pk>/revoke/",
        views.ApiKeyRevokeView.as_view(),
        name="api-key-revoke",
    ),
]
