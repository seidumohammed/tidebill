from datetime import timedelta

import pytest
from django.core.management import call_command
from django.utils import timezone

from billing import services
from billing.models import Invoice, Subscription


def start(business, customer=None, plan=None, client=None):
    body = {
        "customer": str((customer or business.customer).pk),
        "plan": str((plan or business.plan).pk),
    }
    return (client or business.owner_client).post(
        business.url("subscriptions/"), body, format="json"
    )


def test_the_whole_life_of_a_subscription(acme):
    created = start(acme)
    assert (
        created.status_code == 201
        and created.json()["customer"]["name"] == "Cy"
    )
    url = acme.url(f"subscriptions/{created.json()['id']}/")
    assert acme.manager_client.post(f"{url}cancel/", {}, format="json").json()[
        "cancel_at_period_end"
    ]
    assert not acme.manager_client.post(f"{url}resume/").json()[
        "cancel_at_period_end"
    ]
    ended = acme.manager_client.post(
        f"{url}cancel/", {"immediately": True}, format="json"
    ).json()
    assert ended["status"] == "cancelled" and ended["ended_on"]
    counts = {
        status: (
            acme.viewer_client.get(
                acme.url(f"subscriptions/?status={status}")
            ).json()["count"]
        )
        for status in ("live", "cancelled", "all")
    }
    assert counts == {"live": 0, "cancelled": 1, "all": 1}


def test_a_broken_rule_gives_a_readable_conflict(acme):
    start(acme)
    response = start(acme)
    assert (
        response.status_code == 409
        and "already has a subscription" in response.json()["detail"]
    )


def test_another_workspaces_customer_or_plan_is_refused(acme, rival):
    assert list(start(acme, customer=rival.customer).json()) == ["customer"]
    assert list(start(acme, plan=rival.plan).json()) == ["plan"]
    url = acme.url(f"subscriptions/{start(acme).json()['id']}/change-plan/")
    assert (
        acme.owner_client.post(
            url, {"plan": str(rival.plan.pk)}, format="json"
        ).status_code
        == 400
    )
    assert Subscription.objects.count() == 1


def test_another_workspaces_subscriptions_and_invoices_cannot_be_reached(
    acme, rival
):
    theirs = start(rival).json()["id"]
    invoice = Invoice.objects.get()
    for path in ("subscriptions/", "invoices/"):
        assert acme.owner_client.get(acme.url(path)).json()["count"] == 0
        assert acme.owner_client.get(rival.url(path)).status_code == 404
    for path in (
        f"subscriptions/{theirs}/cancel/",
        f"subscriptions/{theirs}/resume/",
        f"subscriptions/{theirs}/change-plan/",
        f"invoices/{invoice.pk}/mark-paid/",
        f"invoices/{invoice.pk}/void/",
    ):
        response = acme.owner_client.post(
            acme.url(path), {"plan": str(acme.plan.pk)}, format="json"
        )
        assert response.status_code == 404, path
    invoice.refresh_from_db()
    assert invoice.status == "open"


def test_viewers_can_look_but_not_act(acme):
    subscription = start(acme).json()["id"]
    invoice = acme.viewer_client.get(acme.url("invoices/")).json()["results"][
        0
    ]
    assert start(acme, client=acme.viewer_client).status_code == 403
    for path in (
        f"subscriptions/{subscription}/cancel/",
        f"invoices/{invoice['id']}/void/",
    ):
        assert (
            acme.viewer_client.post(
                acme.url(path), {}, format="json"
            ).status_code
            == 403
        )


def test_invoices_cannot_be_written_directly(acme):
    start(acme)
    url = acme.url(f"invoices/{Invoice.objects.get().pk}/")
    for method in ("put", "patch", "delete"):
        assert (
            getattr(acme.owner_client, method)(
                url, {"total_minor": 1}, format="json"
            ).status_code
            == 405
        )
    assert (
        acme.owner_client.post(
            acme.url("invoices/"), {}, format="json"
        ).status_code
        == 405
    )


def test_invoice_list_filters_and_overdue(acme):
    services.start_subscription(
        customer=acme.customer,
        plan=acme.plan,
        actor=acme.owner,
        today=timezone.localdate() - timedelta(days=15),
    )
    row = acme.owner_client.get(
        acme.url("invoices/?status=open&search=cy")
    ).json()["results"][0]
    assert (
        row["number"] == "INV-00001"
        and row["is_overdue"]
        and len(row["lines"]) == 1
    )
    paid = acme.owner_client.post(
        acme.url(f"invoices/{row['id']}/mark-paid/")
    ).json()
    assert paid["status"] == "paid" and not paid["is_overdue"]
    assert (
        acme.owner_client.get(acme.url("invoices/?status=open")).json()[
            "count"
        ]
        == 0
    )


def test_a_subscribed_customer_cannot_be_archived(acme):
    subscription = start(acme).json()["id"]
    url = acme.url(f"customers/{acme.customer.pk}/archive/")
    assert acme.owner_client.post(url).status_code == 409
    cancel = acme.url(f"subscriptions/{subscription}/cancel/")
    acme.owner_client.post(cancel, {"immediately": True}, format="json")
    assert acme.owner_client.post(url).status_code == 200


def test_overview_adds_up_open_invoices(acme):
    start(acme)
    data = acme.owner_client.get(acme.url("overview/")).json()
    assert data["live_subscriptions"] == 1
    assert data["amounts_due"] == [
        {"currency": "USD", "invoices": 1, "total_minor": 4900}
    ]


def test_the_billing_command_renews_and_logs_as_automatic(acme):
    services.start_subscription(
        customer=acme.customer,
        plan=acme.plan,
        actor=acme.owner,
        today=timezone.localdate() - timedelta(days=32),
    )
    call_command("run_billing")
    call_command("run_billing")
    assert Invoice.objects.count() == 2
    recent = acme.owner_client.get(acme.url("overview/")).json()[
        "recent_activity"
    ]
    assert ("Tidebill", "invoice.issued") in [
        (entry["actor_name"], entry["action"]) for entry in recent
    ]


@pytest.mark.parametrize("path", ["subscriptions/", "invoices/"])
def test_lists_use_a_fixed_number_of_queries(
    acme, path, django_assert_max_num_queries
):
    from billing.models import Customer

    for number in range(5):
        customer = Customer.objects.create(
            workspace=acme.workspace,
            name=f"P{number}",
            email=f"p{number}@x.test",
        )
        start(acme, customer=customer)
    with django_assert_max_num_queries(9):
        assert acme.owner_client.get(acme.url(path)).json()["count"] == 5
