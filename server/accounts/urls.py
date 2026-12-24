from django.urls import path

from . import views

urlpatterns = [
    path("session/", views.SessionView.as_view(), name="session"),
    path("sign-in/", views.SignInView.as_view(), name="sign-in"),
    path("demo/", views.DemoSignInView.as_view(), name="demo"),
    path("register/", views.RegisterView.as_view(), name="register"),
    path("sign-out/", views.SignOutView.as_view(), name="sign-out"),
]
