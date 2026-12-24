import pytest
from django.db import IntegrityError, transaction

from billing.models import Customer, Plan
from workspaces.models import Activity

PLAN = {
    "name": "Pro",
    "amount_minor": 9900,
    "currency": "GHS",
    "interval": "month",
    "trial_days": 7,
}


def test_create_plan_and_log_it(acme):
    response = acme.owner_client.post(acme.url("plans/"), PLAN, format="json")
    assert (
        response.status_code == 201 and response.json()["amount_minor"] == 9900
    )
    entry = Activity.objects.filter(workspace=acme.workspace).first()
    assert (entry.action, entry.subject, entry.actor) == (
        "plan.created",
        "Pro",
        acme.owner,
    )


@pytest.mark.parametrize(
    "change",
    [
        {"amount_minor": 0},
        {"amount_minor": -5},
        {"amount_minor": 49.5},
        {"currency": "XXX"},
        {"interval": "week"},
        {"trial_days": 91},
    ],
)
def test_bad_plans_are_rejected(acme, change):
    response = acme.owner_client.post(
        acme.url("plans/"), PLAN | change, format="json"
    )
    assert response.status_code == 400 and list(response.json()) == list(
        change
    )


@pytest.mark.parametrize(
    "change", [{"amount_minor": 1}, {"currency": "EUR"}, {"interval": "year"}]
)
def test_a_plans_price_cannot_change(acme, change):
    url = acme.url(f"plans/{acme.plan.pk}/")
    assert (
        acme.owner_client.patch(url, change, format="json").status_code == 400
    )
    acme.plan.refresh_from_db()
    assert (
        acme.plan.amount_minor,
        acme.plan.currency,
        acme.plan.interval,
    ) == (4900, "USD", "month")
    assert (
        acme.owner_client.patch(
            url, {"name": "Renamed"}, format="json"
        ).status_code
        == 200
    )


def test_the_database_itself_refuses_a_free_plan(acme):
    with pytest.raises(IntegrityError), transaction.atomic():
        Plan.objects.filter(pk=acme.plan.pk).update(amount_minor=0)


def test_customer_emails_are_unique_in_a_workspace_but_not_across_them(
    acme, rival
):
    body = {"name": "Again", "email": "CY@acme.test"}
    response = acme.owner_client.post(
        acme.url("customers/"), body, format="json"
    )
    assert response.status_code == 400 and "email" in response.json()
    assert (
        rival.owner_client.post(
            rival.url("customers/"), body, format="json"
        ).status_code
        == 201
    )


def test_archive_and_restore_are_safe_to_repeat(acme):
    url = acme.url(f"customers/{acme.customer.pk}/")
    for _ in range(2):
        assert acme.owner_client.post(f"{url}archive/").json()["archived_at"]
    assert (
        acme.workspace.activity.filter(action="customer.archived").count() == 1
    )
    assert acme.owner_client.get(acme.url("customers/")).json()["count"] == 0
    assert (
        acme.owner_client.get(acme.url("customers/?status=archived")).json()[
            "count"
        ]
        == 1
    )
    assert (
        acme.owner_client.post(f"{url}restore/").json()["archived_at"] is None
    )


def test_an_archived_plan_frees_its_name_and_cannot_return_while_it_is_taken(
    acme,
):
    url = acme.url(f"plans/{acme.plan.pk}/")
    acme.owner_client.post(f"{url}archive/")
    assert (
        acme.owner_client.post(
            acme.url("plans/"), PLAN | {"name": "basic"}, format="json"
        ).status_code
        == 201
    )
    assert acme.owner_client.post(f"{url}restore/").status_code == 400


def test_records_cannot_be_deleted(acme):
    assert (
        acme.owner_client.delete(
            acme.url(f"customers/{acme.customer.pk}/")
        ).status_code
        == 405
    )
    assert Customer.objects.filter(pk=acme.customer.pk).exists()


def test_a_failed_log_entry_undoes_the_change(acme, monkeypatch):
    def fail(*args):
        raise RuntimeError

    monkeypatch.setattr("billing.views.record", fail)
    with pytest.raises(RuntimeError):
        acme.owner_client.post(acme.url("plans/"), PLAN, format="json")
    assert not Plan.objects.filter(name="Pro").exists()


def test_search_and_paging_use_a_fixed_number_of_queries(
    acme, django_assert_num_queries
):
    Customer.objects.bulk_create(
        Customer(
            workspace=acme.workspace,
            name=f"Person {n:02}",
            email=f"p{n}@x.test",
            company="Kite",
        )
        for n in range(25)
    )
    with django_assert_num_queries(
        5
    ):  # session, user, membership, count, page
        page = acme.owner_client.get(acme.url("customers/?search=kite")).json()
    assert page["count"] == 25 and len(page["results"]) == 20 and page["next"]


def test_overview_counts(acme):
    acme.owner_client.post(acme.url(f"customers/{acme.customer.pk}/archive/"))
    data = acme.viewer_client.get(acme.url("overview/")).json()
    assert (
        data["active_customers"],
        data["archived_customers"],
        data["active_plans"],
    ) == (0, 1, 1)
    assert data["recent_activity"][0]["action"] == "customer.archived"
