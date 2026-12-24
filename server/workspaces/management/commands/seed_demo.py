from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from billing import services
from billing.models import Customer, Plan
from workspaces.models import Membership, Role, Workspace
from workspaces.services import record

# Made-up people and companies, for local development only.
PASSWORD = "tidebill-demo-2026"  # noqa: S105
PEOPLE = [
    ("owner@example.com", "Ama Boateng", Role.OWNER),
    ("viewer@example.com", "Jonas Keller", Role.VIEWER),
]
PLANS = [
    ("Starter", "For one person getting set up", 1900, "month", 14),
    ("Studio", "For small teams that share projects", 4900, "month", 14),
    ("Studio yearly", "Twelve months for the price of ten", 49000, "year", 14),
    ("Agency", "Unlimited projects and priority support", 12900, "month", 0),
]
FIRST = ["Lena", "Kofi", "Priya", "Mateo", "Aisha", "Tom", "Yuki", "Clara", "Samir"]
LAST = ["Hartmann", "Mensah", "Nair", "Rossi", "Okafor", "Whitley"]
COMPANIES = ["Northlight Studio", "Paper Kite", "Harbour & Co", "Juniper Labs", "Fieldnote Press", ""]


class Command(BaseCommand):
    help = "Create a demo workspace with made-up customers and plans. Safe to run again."

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("The demo accounts have a public password, so this only runs with DEBUG on.")
        workspace, created = Workspace.objects.get_or_create(
            slug="brightdesk", defaults={"name": "Brightdesk Software"}
        )
        if not created:
            if workspace.subscriptions.exists():
                self.stdout.write("The demo workspace already exists.")
            else:
                self.add_billing_history(workspace)
            return
        users = []
        for email, name, role in PEOPLE:
            user = User.objects.filter(email=email).first()
            user = user or User.objects.create_user(email, PASSWORD, name=name)
            Membership.objects.create(workspace=workspace, user=user, role=role)
            users.append(user)
        record(workspace, users[0], "workspace.created", workspace)
        for name, description, amount, interval, trial in PLANS:
            plan = Plan.objects.create(
                workspace=workspace, name=name, description=description, amount_minor=amount,
                currency="USD", interval=interval, trial_days=trial,
            )  # fmt: skip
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
        self.add_billing_history(workspace)
        self.stdout.write(
            self.style.SUCCESS("Demo workspace created. The sign-in details are in the README.")
        )

    def add_billing_history(self, workspace):
        """Replay the last 80 days, a day at a time, so the demo has a believable history."""
        owner = User.objects.get(email=PEOPLE[0][0])
        customers = list(workspace.customers.active().order_by("email")[:14])
        plans = list(workspace.plans.active())
        today = timezone.localdate()
        for days_ago in range(80, -1, -1):
            day = today - timedelta(days=days_ago)
            for due in workspace.subscriptions.filter(current_period_end__lte=day):
                services.renew_subscription(due.pk, today=day)
            if days_ago % 6 == 2 and customers:
                customer, plan = customers.pop(0), plans[len(customers) % len(plans)]
                services.start_subscription(customer=customer, plan=plan, actor=owner, today=day)
            for invoice in workspace.invoices.filter(status="open", issued_on__lte=day - timedelta(days=9)):
                if invoice.number % 5:
                    services.mark_invoice_paid(invoice, actor=owner)
        leaving = workspace.subscriptions.filter(status="active").first()
        services.cancel_subscription(leaving, actor=owner)
        self.stdout.write("Added demo subscriptions and invoices.")
