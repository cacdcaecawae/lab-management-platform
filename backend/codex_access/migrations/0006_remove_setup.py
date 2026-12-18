from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("codex_access", "0005_key_budgets")]

    operations = [
        migrations.RemoveField(model_name="codexgrant", name="ticket_digest"),
        migrations.RemoveField(model_name="codexgrant", name="ticket_until"),
    ]
