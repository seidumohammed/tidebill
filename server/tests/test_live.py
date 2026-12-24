"""What the public can and cannot do on a live server."""

from datetime import timedelta

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from billing import ledger, revenue
from billing.models import Customer, Invoice, Plan, Refund, Subscription
from workspaces import demo
from workspaces.models import Membership, Role, Workspace
from workspaces.services import create_workspace

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def short_history(monkeypatch):
    """Building the full year takes seconds. One test below does it."""
    monkeypatch.setattr(demo, "DAYS", 20)


@pytest.fixture
def full_year(short_history, monkeypatch):
    monkeypatch.setattr(demo, "DAYS", 360)


@pytest.fixture
def live_demo(settings):
    settings.DEMO_ENABLED = True
    demo.build_demo()


def test_the_demo_opens_without_a_password(live_demo):
    client = APIClient()
    session = client.post("/api/auth/demo/").json()
    assert session["is_demo"] and session["workspaces"][0]["role"] == "viewer"
    assert (
        client.get(f"/api/workspaces/{demo.SLUG}/invoices/").json()["count"]
        > 0
    )


def test_the_full_demo_tells_a_whole_story(full_year):
    demo.build_demo()
    workspace = Workspace.objects.get(slug=demo.SLUG)
    months = revenue.report(workspace, months=12, today=timezone.localdate())[
        "currencies"
    ][0]["months"]
    for kind in ("new", "returning", "increased", "decreased", "lost"):
        assert any(month[f"{kind}_minor"] for month in months), kind
    assert months[-1]["closing_minor"] > months[5]["closing_minor"] > 0
    assert all(month["received_minor"] >= 0 for month in months)
    assert set(workspace.invoices.values_list("status", flat=True)) == {
        "open",
        "paid",
    }
    assert Refund.objects.count() == 1
    assert not ledger.problems(workspace)


def test_the_demo_is_off_unless_switched_on(settings):
    demo.build_demo()
    settings.DEMO_ENABLED = False
    assert APIClient().post("/api/auth/demo/").status_code == 404
    assert not APIClient().get("/api/auth/session/").json()["demo_available"]


def test_the_demo_needs_a_csrf_token(live_demo):
    assert (
        APIClient(enforce_csrf_checks=True).post("/api/auth/demo/").status_code
        == 403
    )


def test_nobody_can_sign_in_to_public_demo_accounts_with_a_form(live_demo):
    for email, _, _ in demo.PEOPLE:
        for password in ("tidebill-demo-2026", "None", " "):
            body = {"email": email, "password": password}
            assert (
                APIClient()
                .post("/api/auth/sign-in/", body, format="json")
                .status_code
                == 400
            )


def test_going_live_removes_the_local_password():
    demo.build_demo(password="tidebill-demo-2026")
    demo.build_demo()
    assert not any(user.has_usable_password() for user in User.objects.all())


def test_a_demo_visitor_cannot_change_anything(live_demo):
    client = APIClient()
    client.post("/api/auth/demo/")
    base = f"/api/workspaces/{demo.SLUG}/"
    customer, plan = Customer.objects.first(), Plan.objects.first()
    subscription, invoice = (
        Subscription.objects.first(),
        Invoice.objects.first(),
    )
    person = Membership.objects.get(role="owner")
    attempts = [
        ("post", "customers/"),
        ("patch", f"customers/{customer.pk}/"),
        ("post", f"customers/{customer.pk}/archive/"),
        ("post", f"customers/{customer.pk}/restore/"),
        ("post", "plans/"),
        ("patch", f"plans/{plan.pk}/"),
        ("post", f"plans/{plan.pk}/archive/"),
        ("post", f"plans/{plan.pk}/restore/"),
        ("post", "subscriptions/"),
        ("post", f"subscriptions/{subscription.pk}/cancel/"),
        ("post", f"subscriptions/{subscription.pk}/resume/"),
        ("post", f"subscriptions/{subscription.pk}/change-plan/"),
        ("post", f"invoices/{invoice.pk}/mark-paid/"),
        ("post", f"invoices/{invoice.pk}/void/"),
        ("post", f"invoices/{invoice.pk}/send/"),
        ("post", f"invoices/{invoice.pk}/refund/"),
        ("patch", f"members/{person.pk}/"),
        ("delete", f"members/{person.pk}/"),
        ("get", "invitations/"),
        ("post", "invitations/"),
        ("get", "api-keys/"),
        ("post", "api-keys/"),
    ]
    for method, path in attempts:
        assert (
            getattr(client, method)(base + path, {}, format="json").status_code
            == 403
        ), path


@pytest.mark.parametrize("danger", ["staff", "editor", "elsewhere"])
def test_the_demo_closes_if_its_account_could_do_more(live_demo, danger):
    user = User.objects.get(email=demo.VISITOR_EMAIL)
    if danger == "staff":
        User.objects.filter(pk=user.pk).update(is_staff=True)
    elif danger == "editor":
        Membership.objects.filter(user=user).update(role=Role.MANAGER)
    else:
        create_workspace(name="Other", owner=user)
    assert APIClient().post("/api/auth/demo/").status_code == 404


def test_an_old_demo_is_rebuilt_and_other_workspaces_are_untouched(
    live_demo, acme
):
    week = timedelta(days=7)
    assert not demo.build_demo(rebuild_after=week)
    Workspace.objects.filter(slug=demo.SLUG).update(
        created_at=timezone.now() - timedelta(days=8)
    )
    old = Workspace.objects.get(slug=demo.SLUG).pk
    assert demo.build_demo(rebuild_after=week)
    assert Workspace.objects.get(slug=demo.SLUG).pk != old
    assert acme.workspace.customers.count() == 1


def test_registration_can_be_closed(settings):
    settings.REGISTRATION_OPEN = False
    body = {
        "name": "A",
        "email": "a@a.test",
        "password": "correct-horse-battery",
        "workspace_name": "A",
    }
    assert (
        APIClient()
        .post("/api/auth/register/", body, format="json")
        .status_code
        == 403
    )
    assert not User.objects.exists()


def test_forged_addresses_do_not_dodge_the_sign_in_limit(acme):
    body = {"email": "owner@acme.test", "password": "wrong"}
    codes = [
        APIClient()
        .post(
            "/api/auth/sign-in/",
            body,
            format="json",
            HTTP_X_FORWARDED_FOR=f"10.0.0.{n}",
        )
        .status_code
        for n in range(11)
    ]
    assert codes[-1] == 429


def test_prepare_live_can_run_at_every_start(settings):
    settings.DEMO_ENABLED = True
    call_command("prepare_live")
    invoices = Invoice.objects.count()
    call_command("prepare_live")
    assert invoices and Invoice.objects.count() == invoices


def test_the_local_seed_command_refuses_a_live_server(settings):
    settings.DEBUG = False
    with pytest.raises(CommandError):
        call_command("seed_demo")


def test_the_interface_is_served_for_its_own_addresses_only(
    client, settings, tmp_path
):
    (tmp_path / "index.html").write_text("<title>Tidebill</title>")
    settings.FRONTEND_DIST = str(tmp_path)
    for path in ("/", "/w/brightdesk/invoices"):
        response = client.get(path)
        assert response.status_code == 200 and b"Tidebill" in response.content
        assert "default-src 'self'" in response["Content-Security-Policy"]
        assert "no-store" in response["Cache-Control"]
    for path in ("/api/nothing", "/assets/old.js", "/static/none.css"):
        assert client.get(path).status_code == 404


def test_the_health_check_does_not_touch_the_database(
    client, django_assert_num_queries
):
    with django_assert_num_queries(0):
        assert client.get("/healthz").content == b"ok"


def test_the_demo_shows_payments_without_contacting_paystack(
    full_year, live_demo, paystack
):
    from billing import ledger
    from billing.models import Payment, Refund
    from workspaces.models import Workspace

    assert Payment.objects.filter(
        method="paystack", status="succeeded"
    ).exists()
    assert Refund.objects.get().status == "processed"
    assert ledger.problems(Workspace.objects.get(is_demo=True)) == []
    assert paystack.calls == []
