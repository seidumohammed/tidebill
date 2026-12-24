import csv
import io
from datetime import date
from importlib import import_module

import pytest
from django.apps import apps
from django.utils import timezone

from billing import exports, revenue, services
from billing.models import Customer, Invoice, Plan

pytestmark = pytest.mark.django_db
TODAY = date(2027, 6, 15)


@pytest.fixture
def plans(acme):
    def make(name, amount, interval="month", currency="USD"):
        return Plan.objects.create(
            workspace=acme.workspace,
            name=name,
            amount_minor=amount,
            currency=currency,
            interval=interval,
        )

    return make


@pytest.fixture
def join(acme):
    def _join(name, plan, day):
        customer, _ = Customer.objects.get_or_create(
            workspace=acme.workspace, name=name, email=f"{name.lower()}@x.test"
        )
        return services.start_subscription(
            customer=customer, plan=plan, actor=acme.owner, today=day
        )

    return _join


def bill_until(day):
    services.renew_due_subscriptions(today=day)


def months(acme, count=6, currency="USD", today=TODAY):
    sections = revenue.report(acme.workspace, months=count, today=today)[
        "currencies"
    ]
    section = next(item for item in sections if item["currency"] == currency)
    return {month["month"].month: month for month in section["months"]}


def test_each_kind_of_movement(acme, plans, join):
    """Worked out by hand first.

    January to June 2027, prices of 10, 30 and 120 a year.
    """
    small, large, yearly = (
        plans("Small", 1000),
        plans("Large", 3000),
        plans("Year", 12000, "year"),
    )
    leaver = join("Lena", small, date(2027, 1, 10))
    grower = join("Gus", small, date(2027, 2, 5))
    shrinker = join("Sia", large, date(2027, 2, 20))
    join("Yan", yearly, date(2027, 3, 1))
    services.change_plan(grower, large, actor=acme.owner)
    services.change_plan(shrinker, small, actor=acme.owner)
    bill_until(date(2027, 3, 31))
    services.cancel_subscription(
        leaver, actor=acme.owner, immediately=True, today=date(2027, 4, 2)
    )
    bill_until(date(2027, 5, 9))
    join("Lena", large, date(2027, 5, 10))
    bill_until(TODAY)

    seen = months(acme)
    fields = [
        "opening",
        "new",
        "returning",
        "increased",
        "decreased",
        "lost",
        "closing",
    ]
    actual = {
        name: [month[f"{field}_minor"] for field in fields]
        for name, month in seen.items()
    }
    assert actual == {
        1: [0, 1000, 0, 0, 0, 0, 1000],
        2: [1000, 4000, 0, 0, 0, 0, 5000],
        3: [5000, 1000, 0, 2000, -2000, 0, 6000],
        4: [6000, 0, 0, 0, 0, -1000, 5000],
        5: [5000, 0, 3000, 0, 0, 0, 8000],
        6: [8000, 0, 0, 0, 0, 0, 8000],
    }
    assert seen[1]["lost_percent"] is None
    assert seen[4]["lost_percent"] == 25.0
    assert (seen[5]["customers_gained"], seen[5]["customers_closing"]) == (
        1,
        4,
    )


def test_the_movements_always_explain_the_change(acme, plans, join):
    """Prices that do not divide by 12, over a longer time."""
    odd = [
        plans("A", 1001, "year"),
        plans("B", 777),
        plans("C", 9999, "year"),
        plans("D", 1),
    ]
    for number in range(16):
        subscription = join(
            f"C{number}",
            odd[number % 4],
            date(2025, 1 + number % 12, 1 + number),
        )
        if number % 3 == 0:
            services.cancel_subscription(subscription, actor=acme.owner)
        elif number % 3 == 1:
            services.change_plan(
                subscription, odd[(number + 1) % 4], actor=acme.owner
            )
    bill_until(TODAY)
    report = revenue.report(acme.workspace, months=24, today=TODAY)[
        "currencies"
    ][0]
    before = None
    for month in report["months"]:
        moves = [
            "opening",
            "new",
            "returning",
            "increased",
            "decreased",
            "lost",
        ]
        assert (
            sum(month[f"{name}_minor"] for name in moves)
            == month["closing_minor"]
        )
        assert (
            month["customers_opening"]
            + month["customers_gained"]
            - month["customers_lost"]
            == month["customers_closing"]
        )
        assert before in (None, month["opening_minor"])
        before = month["closing_minor"]
    assert sum(plan["monthly_minor"] for plan in report["plans"]) == before > 0


def test_a_trial_counts_only_once_it_is_paid_for(acme, plans, join):
    plan = plans("Trial", 5000)
    plan.trial_days = 30
    plan.save()
    join("Tess", plan, date(2027, 5, 20))
    assert (
        revenue.report(acme.workspace, months=6, today=TODAY)["currencies"]
        == []
    )
    bill_until(date(2027, 6, 19))
    assert months(acme, today=date(2027, 6, 19))[6]["new_minor"] == 5000


def test_leaving_today_and_leaving_at_the_end(acme, plans, join):
    now, later = (
        join("Now", plans("One", 1000), TODAY),
        join("Later", plans("Two", 500), TODAY),
    )
    services.cancel_subscription(
        now, actor=acme.owner, immediately=True, today=TODAY
    )
    services.cancel_subscription(later, actor=acme.owner)
    assert months(acme)[6]["closing_minor"] == 500
    bill_until(date(2027, 7, 15))
    assert months(acme, today=date(2027, 7, 14))[7]["closing_minor"] == 500
    assert months(acme, today=date(2027, 7, 15))[7]["lost_minor"] == -500


def test_a_late_job_does_not_look_like_a_lost_customer(acme, plans, join):
    join("Ola", plans("One", 1000), date(2027, 5, 10))
    assert (
        months(acme)[6]["closing_minor"] == 1000
    )  # The renewal of 10 June has not run yet.


def test_voiding_does_not_change_revenue_and_received_money_is_separate(
    acme, plans, join
):
    today = timezone.localdate()
    paid = join("Pia", plans("One", 1000), today).invoices.get()
    void = join("Vic", plans("Two", 500), today).invoices.get()
    services.mark_invoice_paid(paid, actor=acme.owner)
    services.void_invoice(void, actor=acme.owner)
    month = months(acme, today=today)[today.month]
    assert (month["closing_minor"], month["received_minor"]) == (1500, 1000)


def test_currencies_and_workspaces_are_kept_apart(acme, rival, plans, join):
    join("Ada", plans("Dollar", 1000), TODAY)
    join("Bea", plans("Cedi", 7000, currency="GHS"), TODAY)
    services.start_subscription(
        customer=rival.customer,
        plan=rival.plan,
        actor=rival.owner,
        today=TODAY,
    )
    sections = revenue.report(acme.workspace, months=6, today=TODAY)[
        "currencies"
    ]
    assert [
        (s["currency"], s["months"][-1]["closing_minor"]) for s in sections
    ] == [
        ("GHS", 7000),
        ("USD", 1000),
    ]


def test_the_number_of_queries_does_not_grow(
    acme, plans, join, django_assert_num_queries
):
    for number in range(5):
        join(f"C{number}", plans(f"P{number}", 100), date(2027, number + 1, 1))
    with django_assert_num_queries(3):
        revenue.report(acme.workspace, months=24, today=TODAY)


def test_the_api(acme, rival, plans, join):
    join("Ada", plans("Dollar", 1000), timezone.localdate())
    body = acme.viewer_client.get(acme.url("revenue/?months=6")).json()
    assert len(body["currencies"][0]["months"]) == 6
    assert body["currencies"][0]["plans"] == [
        {"plan": "Dollar", "customers": 1, "monthly_minor": 1000}
    ]
    assert (
        acme.viewer_client.get(acme.url("revenue/?months=999")).status_code
        == 400
    )
    assert (
        rival.owner_client.get(rival.url("revenue/")).json()["currencies"]
        == []
    )
    for path in ["revenue/", "revenue/export/", "invoices/export/"]:
        assert rival.owner_client.get(acme.url(path)).status_code == 404


def read_csv(response):
    assert response["Content-Type"].startswith("text/csv")
    return list(
        csv.DictReader(
            io.StringIO(
                b"".join(response.streaming_content).decode("utf-8-sig")
            )
        )
    )


def test_csv_files(acme, plans, join):
    today = timezone.localdate()
    services.mark_invoice_paid(
        join("Zoë", plans("Dollar", 1005), today).invoices.get(),
        actor=acme.owner,
    )
    join("Bea", plans("Other", 300), today)
    rows = read_csv(
        acme.viewer_client.get(acme.url("invoices/export/?status=paid"))
    )
    assert [
        (r["Invoice"], r["Customer"], r["Plan"], r["Total"]) for r in rows
    ] == [("INV-00001", "Zoë", "Dollar", "10.05")]
    assert (
        len(
            read_csv(
                acme.viewer_client.get(acme.url("invoices/export/?search=bea"))
            )
        )
        == 1
    )
    last = read_csv(
        acme.viewer_client.get(acme.url("revenue/export/?months=6"))
    )[-1]
    assert (last["Month"], last["New"], last["Received"]) == (
        f"{today:%Y-%m}",
        "13.05",
        "10.05",
    )


@pytest.mark.parametrize(
    "name", ["=1+1", "+1", "-1", "@SUM(A1)", " =1+1", "\t=1", "\r=1"]
)
def test_a_name_cannot_become_a_formula(name):
    assert exports.text(name).startswith("'")


def test_csv_amounts():
    assert [exports.amount(value) for value in [0, 5, 1234, -50, -1234]] == [
        "0.00",
        "0.05",
        "12.34",
        "-0.50",
        "-12.34",
    ]


def test_older_invoices_find_their_plan(acme, plans, join):
    small, large = plans("Small", 1000), plans("Large", 3000)
    plans("Twin", 1000)
    plans("Yearly twin", 1000, "year")
    subscription = join("Gus", small, date(2027, 4, 1))
    services.change_plan(subscription, large, actor=acme.owner)
    bill_until(date(2027, 5, 1))
    expected = list(
        Invoice.objects.order_by("number").values_list("plan", flat=True)
    )
    assert expected == [small.pk, large.pk]
    allow_missing_plans()
    Invoice.objects.update(plan=None)
    import_module("billing.migrations.0008_fill_invoice_plan").fill(apps, None)
    assert (
        list(Invoice.objects.order_by("number").values_list("plan", flat=True))
        == expected
    )


def allow_missing_plans():
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute(
            "ALTER TABLE billing_invoice ALTER COLUMN plan_id DROP NOT NULL"
        )
