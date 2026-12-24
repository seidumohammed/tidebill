import uuid

from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

from workspaces.models import Workspace


class Currency(models.TextChoices):
    """Only currencies with 100 smaller units. Yen and similar would need different rounding."""

    GHS = "GHS", "Ghanaian cedi"
    USD = "USD", "US dollar"
    EUR = "EUR", "Euro"
    GBP = "GBP", "Pound sterling"
    NGN = "NGN", "Nigerian naira"
    KES = "KES", "Kenyan shilling"


class Interval(models.TextChoices):
    MONTH = "month", "Monthly"
    YEAR = "year", "Yearly"


class ArchivableQuerySet(models.QuerySet):
    def active(self):
        return self.filter(archived_at=None)

    def archived(self):
        return self.exclude(archived_at=None)


class WorkspaceRecord(models.Model):
    """Shared by everything a workspace owns. Records are archived, never deleted."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    archived_at = models.DateTimeField(null=True, blank=True)

    objects = ArchivableQuerySet.as_manager()

    class Meta:
        abstract = True

    def set_archived(self, archived):
        """Returns False when there was nothing to change, so repeating a request is harmless."""
        if archived == (self.archived_at is not None):
            return False
        self.archived_at = timezone.now() if archived else None
        self.save(update_fields=["archived_at", "updated_at"])
        return True


class Customer(WorkspaceRecord):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="customers")
    name = models.CharField(max_length=120)
    email = models.EmailField()
    company = models.CharField(max_length=120, blank=True)
    notes = models.TextField(max_length=1000, blank=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint("workspace", Lower("email"), name="customer_email_unique_in_workspace"),
        ]
        indexes = [models.Index(fields=["workspace", "name"], name="customer_by_name")]

    def __str__(self):
        return self.name


class Plan(WorkspaceRecord):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="plans")
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=200, blank=True)
    amount_minor = models.PositiveBigIntegerField(help_text="Price in the smallest unit: 4900 is 49.00.")
    currency = models.CharField(max_length=3, choices=Currency)
    interval = models.CharField(max_length=5, choices=Interval)
    trial_days = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["amount_minor", "name", "id"]
        constraints = [
            models.UniqueConstraint(
                "workspace",
                Lower("name"),
                condition=models.Q(archived_at=None),
                name="active_plan_name_unique_in_workspace",
            ),
            models.CheckConstraint(condition=models.Q(amount_minor__gt=0), name="plan_amount_positive"),
            models.CheckConstraint(condition=models.Q(trial_days__lte=90), name="plan_trial_at_most_90_days"),
            models.CheckConstraint(
                condition=models.Q(currency__in=Currency.values), name="plan_currency_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(interval__in=Interval.values), name="plan_interval_valid"
            ),
        ]

    def __str__(self):
        return self.name
