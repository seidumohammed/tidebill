"""Delete the made-up business that the public demo used."""

from django.db import migrations

PEOPLE = ["owner@example.com", "viewer@example.com"]


def remove(apps, schema_editor):
    demos = apps.get_model("workspaces", "Workspace").objects.filter(
        is_demo=True
    )
    if demos.exists():
        with schema_editor.connection.cursor() as cursor:
            cursor.execute("SET LOCAL tidebill.allow_ledger_delete = 'on'")
        demos.delete()
        with schema_editor.connection.cursor() as cursor:
            cursor.execute("SET LOCAL tidebill.allow_ledger_delete = 'off'")
    # example.com belongs to nobody, so these were never real people.
    apps.get_model("accounts", "User").objects.filter(
        email__in=PEOPLE, memberships=None
    ).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0001_initial"),
        ("billing", "0010_invitation_email"),
        ("workspaces", "0004_team"),
    ]

    operations = [migrations.RunPython(remove, migrations.RunPython.noop)]
