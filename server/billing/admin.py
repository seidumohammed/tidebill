from django.contrib import admin

from .models import Customer, Email, Invoice, InvoiceLine, Plan, Subscription


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ["name", "email", "workspace", "archived_at"]
    list_select_related = ["workspace"]
    search_fields = ["name", "email"]


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    list_display = ["name", "amount_minor", "currency", "interval", "workspace", "archived_at"]
    list_select_related = ["workspace"]

    def get_readonly_fields(self, request, obj=None):
        return ["amount_minor", "currency", "interval"] if obj else []


class ReadOnly:
    """Billing records change only through billing.services, which locks and logs."""

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Subscription)
class SubscriptionAdmin(ReadOnly, admin.ModelAdmin):
    list_display = ["customer", "plan", "status", "current_period_end", "workspace"]
    list_filter = ["status"]
    list_select_related = ["customer", "plan", "workspace"]


class InvoiceLineInline(ReadOnly, admin.TabularInline):
    model = InvoiceLine


@admin.register(Invoice)
class InvoiceAdmin(ReadOnly, admin.ModelAdmin):
    list_display = ["label", "customer_name", "total_minor", "currency", "status", "workspace"]
    list_filter = ["status"]
    list_select_related = ["workspace"]
    inlines = [InvoiceLineInline]


@admin.register(Email)
class EmailAdmin(ReadOnly, admin.ModelAdmin):
    list_display = ["to", "kind", "invoice", "status", "attempts", "last_error", "created_at"]
    list_filter = ["status", "kind"]
    list_select_related = ["invoice"]
