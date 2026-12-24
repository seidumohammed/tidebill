from django.db import migrations
from django.utils import timezone


def write_history(apps, schema_editor):
    """Write the entries that older invoices would have had."""
    invoice_model = apps.get_model("billing", "Invoice")
    payment_model = apps.get_model("billing", "Payment")
    entry_model = apps.get_model("billing", "LedgerEntry")
    posting_model = apps.get_model("billing", "LedgerPosting")

    def post(invoice, kind, source, day, debit, credit):
        entry = entry_model.objects.create(
            workspace_id=invoice.workspace_id,
            invoice=invoice,
            kind=kind,
            source=source,
            currency=invoice.currency,
            entry_date=day,
        )
        if invoice.total_minor:
            posting_model.objects.create(
                entry=entry, account=debit, amount_minor=invoice.total_minor
            )
            posting_model.objects.create(
                entry=entry, account=credit, amount_minor=-invoice.total_minor
            )

    for invoice in (
        invoice_model.objects.filter(ledger_entries=None)
        .order_by("issued_on", "number")
        .iterator()
    ):
        post(
            invoice,
            "invoice_issued",
            f"issued:{invoice.pk}",
            invoice.issued_on,
            "receivable",
            "revenue",
        )
        if invoice.status == "paid":
            payment = payment_model.objects.create(
                workspace_id=invoice.workspace_id,
                invoice=invoice,
                # A fixed reference: this old model does not know how to
                # make one.
                reference=f"tb-{invoice.pk.hex}",
                method="manual",
                status="succeeded",
                amount_minor=invoice.total_minor,
                currency=invoice.currency,
                paid_at=invoice.paid_at,
            )
            day = timezone.localdate(invoice.paid_at)
            post(
                invoice,
                "payment_received",
                f"payment:{payment.pk}",
                day,
                "outside",
                "receivable",
            )
        elif invoice.status == "void":
            # The day it was voided was not kept on the invoice.
            post(
                invoice,
                "invoice_voided",
                f"voided:{invoice.pk}",
                invoice.issued_on,
                "revenue",
                "receivable",
            )


class Migration(migrations.Migration):
    dependencies = [("billing", "0005_ledger_rules")]

    operations = [
        migrations.RunPython(write_history, migrations.RunPython.noop)
    ]
