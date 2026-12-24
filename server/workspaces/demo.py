"""The demo workspace. Every person and company in it is made up."""

from datetime import datetime, time, timedelta
from uuid import uuid4

from django.db import connection, transaction
from django.utils import timezone

from accounts.models import User
from billing import emails, payments, services
from billing.models import Customer, Payment, Plan, Refund

from .models import Membership, Role, Workspace
from .services import record

SLUG = "brightdesk"
OWNER_EMAIL = "owner@example.com"
VISITOR_EMAIL = "viewer@example.com"
PEOPLE = [
    (OWNER_EMAIL, "Ama Boateng", Role.OWNER),
    (VISITOR_EMAIL, "Jonas Keller", Role.VIEWER),
]
PLANS = [
    ("Starter", "For one person getting set up", 1900, "month", 14),
    ("Studio", "For small teams that share projects", 4900, "month", 14),
    ("Studio yearly", "Twelve months for the price of ten", 49000, "year", 14),
    ("Agency", "Unlimited projects and priority support", 12900, "month", 0),
]
FIRST = [
    "Lena",
    "Kofi",
    "Priya",
    "Mateo",
    "Aisha",
    "Tom",
    "Yuki",
    "Clara",
    "Samir",
]
LAST = ["Hartmann", "Mensah", "Nair", "Rossi", "Okafor", "Whitley"]
COMPANIES = [
    "Northlight Studio",
    "Paper Kite",
    "Harbour & Co",
    "Juniper Labs",
    "Fieldnote Press",
    "",
]


def demo_visitor():
    """Return the account a demo visitor uses.

    It is None if the account is missing or could change anything.
    """
    user = User.objects.filter(email=VISITOR_EMAIL, is_active=True).first()
    if user is None or user.is_staff or user.is_superuser:
        return None
    memberships = list(user.memberships.select_related("workspace"))
    safe = (
        len(memberships) == 1
        and memberships[0].role == Role.VIEWER
        and memberships[0].workspace.slug == SLUG
    )
    return user if safe else None


@transaction.atomic
def build_demo(*, password=None, rebuild_after=None):
    """Create the demo if needed.

    Returns True if it was built.

    Without a password nobody can sign in to the demo accounts with a
    form, which is what a public server needs. rebuild_after replaces a
    demo older than that, so its dates stay recent.
    """
    users = []
    for email, name, _ in PEOPLE:
        user = User.objects.filter(email=email).first() or User(
            email=email, name=name
        )
        if user.pk is None or password is None:
            # None makes every password fail.
            user.set_password(password)
            user.save()
        users.append(user)

    Workspace.objects.filter(slug=SLUG, is_demo=False).update(
        is_demo=True
    )  # Demos made before email existed.
    old = Workspace.objects.select_for_update().filter(slug=SLUG).first()
    if old:
        if (
            rebuild_after is None
            or timezone.now() - old.created_at < rebuild_after
        ):
            return False
        with connection.cursor() as cursor:
            # The database keeps the ledger from being deleted, except
            # in a transaction that asks for it.
            cursor.execute("SET LOCAL tidebill.allow_ledger_delete = 'on'")
        old.delete()

    workspace = Workspace.objects.create(
        slug=SLUG, name="Brightdesk Software", is_demo=True
    )
    for user, (_, _, role) in zip(users, PEOPLE, strict=True):
        Membership.objects.create(workspace=workspace, user=user, role=role)
    record(workspace, users[0], "workspace.created", workspace)
    for name, description, amount, interval, trial in PLANS:
        plan = Plan.objects.create(
            workspace=workspace,
            name=name,
            description=description,
            amount_minor=amount,
            currency="USD",
            interval=interval,
            trial_days=trial,
        )
        record(workspace, users[0], "plan.created", plan)
    for number in range(27):
        first, last = FIRST[number % 9], LAST[(number + number // 9) % 6]
        customer = Customer.objects.create(
            workspace=workspace,
            name=f"{first} {last}",
            email=f"{first}.{last}{number}@example.com".lower(),
            company=COMPANIES[number % 6],
        )
        if number > 22:
            record(workspace, users[0], "customer.created", customer)
    _add_billing_history(workspace, owner=users[0])
    return True


DAYS = 360
# What happened in the demo's past, by how many days ago.
LEFT = {255, 200, 145, 88, 52, 24}
CHANGED = {
    230: "Agency",
    170: "Starter",
    118: "Agency",
    66: "Studio",
    38: "Agency",
}
RETURNED = 74


def _add_billing_history(workspace, *, owner):
    """Replay the last twelve months, a day at a time.

    This gives the demo a believable history.
    """
    customers = list(workspace.customers.active().order_by("email")[:24])
    plans = list(workspace.plans.active())
    today = timezone.localdate()
    reminder_days = [days for days, _ in emails.REMINDERS]
    for days_ago in range(DAYS, -1, -1):
        day = today - timedelta(days=days_ago)
        live = workspace.subscriptions.exclude(status="cancelled")
        for due in live.filter(current_period_end__lte=day):
            services.renew_subscription(due.pk, today=day)
        if days_ago % 15 == 5 and customers:
            customer, plan = (
                customers.pop(0),
                plans[len(customers) % len(plans)],
            )
            services.start_subscription(
                customer=customer, plan=plan, actor=owner, today=day
            )
        paying = live.filter(status="active", scheduled_plan=None).order_by(
            "created_at"
        )
        if days_ago in LEFT:
            leaver = paying.filter(plan__interval="month")[len(customers) % 3]
            services.cancel_subscription(
                leaver, actor=owner, immediately=True, today=day
            )
        if plan_name := CHANGED.get(days_ago):
            plan = workspace.plans.get(name=plan_name)
            services.change_plan(
                paying.exclude(plan=plan).first(), plan, actor=owner
            )
        if days_ago == RETURNED:
            gone = workspace.subscriptions.filter(status="cancelled").earliest(
                "ended_on"
            )
            services.start_subscription(
                customer=gone.customer, plan=gone.plan, actor=owner, today=day
            )
        waiting = list(
            workspace.invoices.filter(
                status="open", issued_on__lte=day - timedelta(days=9)
            )
        )
        _collect(waiting, day, owner)
        if any(
            (day - invoice.due_on).days in reminder_days for invoice in waiting
        ):
            emails.queue_reminders(
                today=day, invoices=workspace.invoices.all()
            )
    services.cancel_subscription(paying.first(), actor=owner)


def _collect(waiting, day, owner):
    """Most customers pay after nine days.

    One in five takes forty, so some invoices are always late.
    """
    for invoice in waiting:
        if invoice.number % 5 in (3, 4):
            _pay_online(invoice, day)
        elif invoice.number % 5 or invoice.issued_on <= day - timedelta(
            days=40
        ):
            services.mark_invoice_paid(
                invoice, actor=owner, paid_at=_morning(day)
            )


def _morning(day):
    return timezone.make_aware(datetime.combine(day, time(9, 30)))


def _pay_online(invoice, day):
    """What a Paystack payment leaves behind.

    Nothing here contacts Paystack.
    """
    at = _morning(day)
    payment = Payment.objects.create(
        workspace=invoice.workspace,
        invoice=invoice,
        method=Payment.Method.PAYSTACK,
        amount_minor=invoice.total_minor,
        currency=invoice.currency,
    )
    payments.settle(
        payment, fee_minor=invoice.total_minor * 195 // 10_000, paid_at=at
    )
    if invoice.number == 8:
        refund = Refund.objects.create(
            payment=payment,
            request_id=uuid4(),
            amount_minor=invoice.total_minor // 2,
            reason="Service was down for part of the month",
        )
        payments.finish_refund(
            refund, Refund.Status.PROCESSED, at=at + timedelta(days=2)
        )
