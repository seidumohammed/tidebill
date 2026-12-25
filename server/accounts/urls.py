from django.urls import path

from . import views

urlpatterns = [
    path("session/", views.SessionView.as_view(), name="session"),
    path("sign-in/", views.SignInView.as_view(), name="sign-in"),
    path("sign-out/", views.SignOutView.as_view(), name="sign-out"),
    path("sign-up/", views.SignUpView.as_view(), name="sign-up"),
    path("check-link/", views.CheckLinkView.as_view(), name="check-link"),
    path("register/", views.RegisterView.as_view(), name="register"),
    path(
        "forgot-password/",
        views.ForgotPasswordView.as_view(),
        name="forgot-password",
    ),
    path(
        "reset-password/",
        views.ResetPasswordView.as_view(),
        name="reset-password",
    ),
    path("profile/", views.ProfileView.as_view(), name="profile"),
    path(
        "change-password/",
        views.ChangePasswordView.as_view(),
        name="change-password",
    ),
    path(
        "delete-account/",
        views.DeleteAccountView.as_view(),
        name="delete-account",
    ),
    path("workspaces/", views.NewWorkspaceView.as_view(), name="workspaces"),
]
