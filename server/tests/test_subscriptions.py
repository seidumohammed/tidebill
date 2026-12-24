from datetime import date

import pytest
from django.db import IntegrityError, transaction

from billing import services
from billing.dates import next_period_end
from billing.models import Customer, Invoice, Plan, Subscription
from billing.services import BillingError

START = date(2027, 1, 31)


@pytest.fixture
def subscribe(acme):
    def _subscribe(today=START, **plan_changes):
        if plan_changes:
            Plan.objects.filter(pk=acme.plan.pk).update(**plan_changes)
        return services.start_subscription(
            customer=acme.customer,
            plan=acme.plan,
            actor=acme.owner,
            today=today,
        )

    return _subscribe


def add_plan(business, **changes):
    values = {
        "name": "Pro",
        "amount_minor": 9900,
        "currency": "USD",
        "interval": "month",
    } | changes
    return Plan.objects.create(workspace=business.workspace, **values)


# Dates


@pytest.mark.parametrize(
    ("start", "interval", "anchor", "end"),
    [
        (date(2027, 1, 31), "month", 31, date(2027, 2, 28)),
        (
            date(2027, 2, 28),
            "month",
            31,
            date(2027, 3, 31),
        ),  # Returns to the 31st.
        (date(2028, 1, 31), "month", 31, date(2028, 2, 29)),
        (date(2026, 12, 15), "month", 15, date(2027, 1, 15)),
        (date(2028, 2, 29), "year", 29, date(2029, 2, 28)),
        (date(2031, 2, 28), "year", 29, date(2032, 2, 29)),
    ],
)
def test_period_ends(start, interval, anchor, end):
    assert next_period_end(start, interval, anchor) == end


# Starting


def test_starting_without_a_trial_bills_at_once(acme, subscribe):
    subscription = subscribe()
    invoice = subscription.invoices.get()
    assert (subscription.status, subscription.current_period_end) == (
        "active",
        date(2027, 2, 28),
    )
    assert (invoice.label, invoice.total_minor, invoice.currency) == (
        "INV-00001",
        4900,
        "USD",
    )
    assert (invoice.issued_on, invoice.due_on) == (START, date(2027, 2, 14))
    assert (
        invoice.lines.get().description == "Basic, 31 Jan 2027 to 27 Feb 2027"
    )


def test_a_trial_is_billed_only_when_it_ends(acme, subscribe):
    subscription = subscribe(today=date(2027, 1, 1), trial_days=14)
    assert (
        subscription.status == "trialing"
        and not subscription.invoices.exists()
    )
    assert not services.renew_subscription(
        subscription.pk, today=date(2027, 1, 14)
    )
    assert services.renew_subscription(
        subscription.pk, today=date(2027, 1, 15)
    )
    subscription.refresh_from_db()
    assert (subscription.status, subscription.current_period_end) == (
        "active",
        date(2027, 2, 15),
    )
    assert subscription.invoices.get().period_start == date(2027, 1, 15)


def test_a_customer_has_one_live_subscription(acme, subscribe):
    first = subscribe()
    with pytest.raises(BillingError, match="already has"):
        subscribe()
    services.cancel_subscription(first, actor=acme.owner, immediately=True)
    assert subscribe().pk != first.pk


def test_archived_records_cannot_start(acme, subscribe):
    acme.plan.set_archived(True)
    with pytest.raises(BillingError, match="plan is archived"):
        subscribe()
    acme.plan.set_archived(False)
    acme.customer.set_archived(True)
    with pytest.raises(BillingError, match="customer is archived"):
        subscribe()


# Renewing


def test_renewing_twice_bills_once(acme, subscribe):
    subscription = subscribe()
    assert services.renew_due_subscriptions(today=date(2027, 2, 28)) == (1, 0)
    assert services.renew_due_subscriptions(today=date(2027, 2, 28)) == (0, 0)
    assert subscription.invoices.count() == 2


def test_missed_months_are_caught_up_on_the_right_days(acme, subscribe):
    subscription = subscribe()
    services.renew_subscription(subscription.pk, today=date(2027, 5, 1))
    starts = list(
        subscription.invoices.order_by("number").values_list(
            "period_start", flat=True
        )
    )
    assert starts == [
        START,
        date(2027, 2, 28),
        date(2027, 3, 31),
        date(2027, 4, 30),
    ]


def test_one_failure_does_not_stop_the_others(
    acme, rival, subscribe, monkeypatch
):
    broken = subscribe()
    healthy = services.start_subscription(
        customer=rival.customer,
        plan=rival.plan,
        actor=rival.owner,
        today=START,
    )
    real = services.renew_subscription

    def renew(pk, *, today):
        if pk == broken.pk:
            raise RuntimeError
        return real(pk, today=today)

    monkeypatch.setattr(services, "renew_subscription", renew)
    assert services.renew_due_subscriptions(today=date(2027, 2, 28)) == (1, 1)
    assert healthy.invoices.count() == 2 and broken.invoices.count() == 1


# Cancelling and changing plan


def test_cancelling_keeps_access_until_the_period_ends(acme, subscribe):
    subscription = services.cancel_subscription(subscribe(), actor=acme.owner)
    assert (
        subscription.status == "active" and subscription.cancel_at_period_end
    )
    services.renew_subscription(subscription.pk, today=date(2027, 3, 10))
    subscription.refresh_from_db()
    assert (subscription.status, subscription.ended_on) == (
        "cancelled",
        date(2027, 2, 28),
    )
    assert subscription.invoices.count() == 1


def test_a_scheduled_cancellation_can_be_undone_but_an_ended_one_cannot(
    acme, subscribe
):
    subscription = services.cancel_subscription(subscribe(), actor=acme.owner)
    assert not services.resume_subscription(
        subscription, actor=acme.owner
    ).cancel_at_period_end
    services.cancel_subscription(
        subscription, actor=acme.owner, immediately=True
    )
    with pytest.raises(BillingError, match="has ended"):
        services.resume_subscription(subscription, actor=acme.owner)


def test_a_plan_change_waits_for_renewal(acme, subscribe):
    pro = add_plan(acme)
    subscription = services.change_plan(subscribe(), pro, actor=acme.owner)
    assert (subscription.plan, subscription.scheduled_plan) == (acme.plan, pro)
    pro.set_archived(
        True
    )  # The customer already agreed to it, so it still applies.
    services.renew_subscription(subscription.pk, today=date(2027, 2, 28))
    subscription.refresh_from_db()
    assert (subscription.plan, subscription.scheduled_plan) == (pro, None)
    assert [
        i.total_minor for i in subscription.invoices.order_by("number")
    ] == [4900, 9900]


def test_a_plan_change_in_a_trial_is_immediate_and_keeps_the_trial(
    acme, subscribe
):
    pro = add_plan(acme)
    subscription = subscribe(trial_days=14)
    changed = services.change_plan(subscription, pro, actor=acme.owner)
    assert (changed.plan, changed.scheduled_plan) == (pro, None)
    assert changed.current_period_end == subscription.current_period_end


def test_choosing_the_current_plan_undoes_a_scheduled_change(acme, subscribe):
    subscription = services.change_plan(
        subscribe(), add_plan(acme), actor=acme.owner
    )
    assert (
        services.change_plan(
            subscription, acme.plan, actor=acme.owner
        ).scheduled_plan
        is None
    )


def test_plan_change_refusals(acme, subscribe):
    subscription = subscribe()
    with pytest.raises(BillingError, match="priced in USD"):
        services.change_plan(
            subscription, add_plan(acme, currency="EUR"), actor=acme.owner
        )
    services.cancel_subscription(subscription, actor=acme.owner)
    with pytest.raises(BillingError, match="set to cancel"):
        services.change_plan(
            subscription, add_plan(acme, name="Max"), actor=acme.owner
        )


# Invoices


def test_numbers_have_no_gaps_even_after_a_failure(
    acme, subscribe, monkeypatch
):
    with monkeypatch.context() as patch, pytest.raises(RuntimeError):

        def fail(*args, **kwargs):
            raise RuntimeError

        patch.setattr(services.InvoiceLine.objects, "create", fail)
        subscribe()
    assert not Subscription.objects.exists()
    assert subscribe().invoices.get().number == 1


def test_each_workspace_has_its_own_numbers(acme, rival, subscribe):
    subscribe()
    other = services.start_subscription(
        customer=rival.customer, plan=rival.plan, actor=rival.owner
    )
    assert other.invoices.get().number == 1


def test_an_invoice_keeps_the_details_it_was_issued_with(acme, subscribe):
    invoice = subscribe().invoices.get()
    Customer.objects.filter(pk=acme.customer.pk).update(name="New Name")
    Plan.objects.filter(pk=acme.plan.pk).update(name="New Plan")
    invoice.refresh_from_db()
    assert (
        invoice.customer_name == "Cy"
        and "Basic" in invoice.lines.get().description
    )


def test_paid_and_void_are_final(acme, subscribe):
    invoice = subscribe().invoices.get()
    paid = services.mark_invoice_paid(invoice, actor=acme.owner)
    assert (
        services.mark_invoice_paid(invoice, actor=acme.owner).paid_at
        == paid.paid_at
    )
    with pytest.raises(BillingError, match="already paid"):
        services.void_invoice(invoice, actor=acme.owner)
    assert (
        acme.workspace.activity.filter(action="invoice.marked_paid").count()
        == 1
    )


def test_the_database_refuses_a_second_invoice_for_one_period(acme, subscribe):
    invoice = subscribe().invoices.get()
    invoice.pk, invoice.number, invoice._state.adding = None, 99, True
    with (
        pytest.raises(IntegrityError, match="one_invoice_per_period"),
        transaction.atomic(),
    ):
        invoice.save()
    assert Invoice.objects.count() == 1
