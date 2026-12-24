from django.db import migrations, models


def copy_names(apps, schema_editor):
    Activity = apps.get_model("workspaces", "Activity")
    User = apps.get_model("accounts", "User")
    name = User.objects.filter(pk=models.OuterRef("actor_id")).values("name")[
        :1
    ]
    Activity.objects.filter(actor__isnull=False).update(
        actor_name=models.Subquery(name)
    )
    Activity.objects.filter(actor__isnull=True).update(
        actor_name="Deleted user"
    )


class Migration(migrations.Migration):
    dependencies = [
        ("workspaces", "0001_initial"),
        ("accounts", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="workspace",
            name="last_invoice_number",
            field=models.PositiveIntegerField(default=0, editable=False),
        ),
        migrations.AddField(
            model_name="activity",
            name="actor_name",
            field=models.CharField(
                default="",
                help_text="Kept as it was at the time.",
                max_length=120,
            ),
            preserve_default=False,
        ),
        migrations.RunPython(
            copy_names, migrations.RunPython.noop, elidable=True
        ),
    ]
