from django.db import migrations


def fill(apps, schema_editor):
    """Work out which plan each older invoice was for.

    A plan's price, currency and interval never change, so a plan that
    matches those gives the right amount. If several match, prefer the
    one named on the invoice, then the one the customer is on now.
    """
    Invoice = apps.get_model("billing", "Invoice")
    Plan = apps.get_model("billing", "Plan")
    waiting = (
        Invoice.objects.filter(plan=None)
        .select_related("subscription")
        .prefetch_related("lines")
    )
    for invoice in waiting:
        interval = (
            "year"
            if (invoice.period_end - invoice.period_start).days > 31
            else "month"
        )
        matching = Plan.objects.filter(
            workspace_id=invoice.workspace_id,
            amount_minor=invoice.total_minor,
            currency=invoice.currency,
            interval=interval,
        )
        words = " ".join(line.description for line in invoice.lines.all())
        best = max(
            matching,
            key=lambda plan: (
                words.startswith(f"{plan.name}, "),
                plan.pk == invoice.subscription.plan_id,
            ),
            default=None,
        )
        invoice.plan_id = best.pk if best else invoice.subscription.plan_id
        invoice.save(update_fields=["plan"])


class Migration(migrations.Migration):
    dependencies = [("billing", "0007_invoice_plan")]

    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
