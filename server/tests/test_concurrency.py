"""Real threads with real database connections. Ordinary tests share one connection and cannot catch this."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from threading import Barrier
from time import sleep

import pytest
from django.core import mail
from django.db import connection
from django.utils import timezone

from billing import emails, services
from billing.models import Customer, Email, Invoice, Subscription
from billing.services import BillingError

from .conftest import Business

pytestmark = pytest.mark.django_db(transaction=True)
START = date(2027, 1, 15)
WORKERS = 6


def at_the_same_moment(jobs):
    """Connect first, then start together, and pause before each write.

    Without this the jobs finish one after another and the tests pass even with the locks removed.
    """
    barrier = Barrier(len(jobs))

    def pause_before_writing(execute, sql, params, many, context):
        if sql.startswith(("INSERT", "UPDATE")):
            sleep(0.03)
        return execute(sql, params, many, context)

    def run(job):
        try:
            connection.ensure_connection()
            barrier.wait(timeout=10)
            with connection.execute_wrapper(pause_before_writing):
                return job()
        except BillingError as error:
            return error
        finally:
            connection.close()

    with ThreadPoolExecutor(len(jobs)) as pool:
        return list(pool.map(run, jobs))


@pytest.fixture
def shop(transactional_db):
    return Business("shop")


def test_invoice_numbers_stay_unique_and_gapless(shop):
    customers = [
        Customer.objects.create(workspace=shop.workspace, name=f"C{n}", email=f"c{n}@x.test")
        for n in range(WORKERS)
    ]
    at_the_same_moment(
        [
            lambda c=customer: services.start_subscription(
                customer=c, plan=shop.plan, actor=shop.owner, today=START
            )
            for customer in customers
        ]
    )
    numbers = Invoice.objects.order_by("number").values_list("number", flat=True)
    assert list(numbers) == list(range(1, WORKERS + 1))


def test_double_clicking_start_creates_one_subscription(shop):
    results = at_the_same_moment(
        [
            lambda: services.start_subscription(
                customer=shop.customer, plan=shop.plan, actor=shop.owner, today=START
            )
        ]
        * WORKERS
    )
    assert sum(isinstance(result, Subscription) for result in results) == 1
    assert Subscription.objects.count() == Invoice.objects.count() == 1


def test_two_billing_jobs_bill_once(shop):
    services.start_subscription(customer=shop.customer, plan=shop.plan, actor=shop.owner, today=START)
    results = at_the_same_moment(
        [lambda: services.renew_due_subscriptions(today=date(2027, 2, 15))] * WORKERS
    )
    assert sum(renewed for renewed, _ in results) == 1 and all(failed == 0 for _, failed in results)
    assert Invoice.objects.count() == 2


def test_an_invoice_cannot_be_both_paid_and_void(shop):
    subscription = services.start_subscription(
        customer=shop.customer, plan=shop.plan, actor=shop.owner, today=START
    )
    invoice = subscription.invoices.get()
    results = at_the_same_moment(
        [lambda: services.mark_invoice_paid(invoice, actor=shop.owner)]
        + [lambda: services.void_invoice(invoice, actor=shop.owner)]
    )
    assert sum(isinstance(result, BillingError) for result in results) == 1


def test_many_workers_send_each_email_once(shop):
    for number in range(4):
        customer = Customer.objects.create(
            workspace=shop.workspace, name=f"P{number}", email=f"p{number}@shop.test"
        )
        services.start_subscription(customer=customer, plan=shop.plan, actor=shop.owner)
    at_the_same_moment([emails.send_due_emails] * WORKERS)
    assert sorted(message.to[0] for message in mail.outbox) == [f"p{number}@shop.test" for number in range(4)]
    assert set(Email.objects.values_list("status", "attempts")) == {("sent", 1)}


def test_reminder_jobs_at_the_same_moment_queue_one_reminder(shop):
    long_ago = timezone.localdate() - timedelta(days=16)
    services.start_subscription(customer=shop.customer, plan=shop.plan, actor=shop.owner, today=long_ago)
    results = at_the_same_moment([emails.queue_reminders] * WORKERS)
    assert sorted(results) == [(0, 0)] * (WORKERS - 1) + [(1, 0)]
    assert Email.objects.filter(kind="reminder_1").count() == 1
