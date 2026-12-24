from django.contrib import admin

from .models import (
    Customer,
    Email,
    Invoice,
    InvoiceLine,
    LedgerEntry,
    LedgerPosting,
    Payment,
    Plan,
    Refund,
    Subscription,
)


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ["name", "email", "workspace", "archived_at"]
    list_select_related = ["workspace"]
    search_fields = ["name", "email"]


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    list_display = [
        "name",
        "amount_minor",
        "currency",
        "interval",
        "workspace",
        "archived_at",
    ]
    list_select_related = ["workspace"]

    def get_readonly_fields(self, request, obj=None):
        return ["amount_minor", "currency", "interval"] if obj else []


class ReadOnly:
    """Show billing records without letting anyone edit them.

    They change only through billing.services, which locks and logs.
    """

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Subscription)
class SubscriptionAdmin(ReadOnly, admin.ModelAdmin):
    list_display = [
        "customer",
        "plan",
        "status",
        "current_period_end",
        "workspace",
    ]
    list_filter = ["status"]
    list_select_related = ["customer", "plan", "workspace"]


class InvoiceLineInline(ReadOnly, admin.TabularInline):
    model = InvoiceLine


@admin.register(Invoice)
class InvoiceAdmin(ReadOnly, admin.ModelAdmin):
    list_display = [
        "label",
        "customer_name",
        "total_minor",
        "currency",
        "status",
        "workspace",
    ]
    list_filter = ["status"]
    list_select_related = ["workspace"]
    inlines = [InvoiceLineInline]


@admin.register(Email)
class EmailAdmin(ReadOnly, admin.ModelAdmin):
    list_display = [
        "to",
        "kind",
        "invoice",
        "status",
        "attempts",
        "last_error",
        "created_at",
    ]
    list_filter = ["status", "kind"]
    list_select_related = ["invoice"]


class RefundInline(ReadOnly, admin.TabularInline):
    model = Refund


@admin.register(Payment)
class PaymentAdmin(ReadOnly, admin.ModelAdmin):
    list_display = [
        "reference",
        "invoice",
        "method",
        "status",
        "amount_minor",
        "currency",
        "created_at",
    ]
    list_filter = ["status", "method"]
    list_select_related = ["invoice"]
    search_fields = ["reference"]
    inlines = [RefundInline]


class LedgerPostingInline(ReadOnly, admin.TabularInline):
    model = LedgerPosting


@admin.register(LedgerEntry)
class LedgerEntryAdmin(ReadOnly, admin.ModelAdmin):
    list_display = ["entry_date", "kind", "invoice", "currency", "workspace"]
    list_filter = ["kind"]
    list_select_related = ["invoice", "workspace"]
    inlines = [LedgerPostingInline]
