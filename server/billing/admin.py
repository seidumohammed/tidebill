from django.contrib import admin

from .models import Customer, Plan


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
