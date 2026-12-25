"""What the public can and cannot do on a live server."""

from datetime import timedelta

import pytest
from django.core import mail
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from billing.models import Email, Invoice, LedgerEntry
from billing.services import start_subscription
from workspaces.models import Workspace

pytestmark = pytest.mark.django_db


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
        for n in range(21)
    ]
    assert codes[-1] == 429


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


def test_every_start_does_the_waiting_work(acme):
    """A free server has no worker, so it catches up when it starts."""
    Email.objects.create(kind="sign_up", to="old@new.test")
    Email.objects.update(created_at=timezone.now() - timedelta(days=8))
    invoice = start_subscription(
        customer=acme.customer, plan=acme.plan, actor=acme.owner
    ).invoices.get()
    call_command("prepare_live")
    call_command("prepare_live")
    assert [message.to for message in mail.outbox] == [["cy@acme.test"]]
    assert Email.objects.get().invoice == invoice


@pytest.mark.django_db(transaction=True)
def test_the_upgrade_removes_the_demo_and_nothing_else(acme):
    start_subscription(
        customer=acme.customer, plan=acme.plan, actor=acme.owner
    )
    latest = MigrationExecutor(connection).loader.graph.leaf_nodes()
    old = [("workspaces", "0004_team"), ("billing", "0010_invitation_email")]
    MigrationExecutor(connection).migrate(old)
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE workspaces_workspace SET is_demo = true, "
                "slug = 'brightdesk' WHERE id = %s",
                [acme.workspace.pk],
            )
            cursor.execute(
                "INSERT INTO accounts_user (email, name, password,"
                " is_superuser, is_staff, is_active, date_joined)"
                " VALUES ('viewer@example.com', 'V', '!', false, false,"
                " true, now())"
            )
    finally:
        MigrationExecutor(connection).migrate(latest)
    assert not Workspace.objects.exists() and not Invoice.objects.exists()
    assert not LedgerEntry.objects.exists()
    assert not User.objects.filter(email="viewer@example.com").exists()
    assert User.objects.filter(email="owner@acme.test").exists()
