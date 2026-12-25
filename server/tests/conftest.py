import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from accounts.models import User
from billing.models import Customer, Plan
from workspaces.models import Membership, Role
from workspaces.services import create_workspace

from .fake_paystack import KEY, FakePaystack

PASSWORD = "a-long-test-password"


@pytest.fixture(autouse=True)
def fast_and_isolated(settings):
    settings.PASSWORD_HASHERS = [
        "django.contrib.auth.hashers.MD5PasswordHasher"
    ]
    settings.SECURE_SSL_REDIRECT = False
    settings.REGISTRATION_OPEN = True
    settings.CONTACT_EMAIL = "help@tidebill.test"
    settings.PAYSTACK_SECRET_KEY = settings.PAYSTACK_WEBHOOK_SECRET = ""
    settings.PAYSTACK_URL = "https://api.paystack.co"
    settings.MAILERS = {
        "default": {"BACKEND": "django.core.mail.backends.locmem.EmailBackend"}
    }
    cache.clear()  # Rate limit counters live in the cache.


class Business:
    """A workspace with one signed-in client for each role."""

    def __init__(self, name):
        self.owner = User.objects.create_user(
            f"owner@{name}.test", PASSWORD, name=f"{name} owner"
        )
        self.workspace = create_workspace(name=name, owner=self.owner)
        self.owner_client = self._client(self.owner)
        self.manager_client = self._client(
            self._member("manager", Role.MANAGER)
        )
        self.viewer_client = self._client(self._member("viewer", Role.VIEWER))
        self.customer = Customer.objects.create(
            workspace=self.workspace, name="Cy", email=f"cy@{name}.test"
        )
        self.plan = Plan.objects.create(
            workspace=self.workspace,
            name="Basic",
            amount_minor=4900,
            currency="USD",
            interval="month",
        )

    def _member(self, label, role):
        user = User.objects.create_user(
            f"{label}@{self.workspace.name}.test", PASSWORD, name=label
        )
        Membership.objects.create(
            workspace=self.workspace, user=user, role=role
        )
        return user

    @staticmethod
    def _client(user):
        client = APIClient()
        client.force_login(user)
        return client

    def url(self, path):
        return f"/api/workspaces/{self.workspace.slug}/{path}"


@pytest.fixture
def acme(db):
    return Business("acme")


@pytest.fixture
def rival(db):
    return Business("rival")


@pytest.fixture
def paystack(settings, monkeypatch):
    settings.PAYSTACK_SECRET_KEY = KEY
    fake = FakePaystack()
    monkeypatch.setattr("billing.paystack.httpx.request", fake.request)
    return fake
