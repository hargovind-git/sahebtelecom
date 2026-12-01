from django.db import migrations

METHODS = [("Cash", "1010", 1), ("UPI", "1030", 2), ("Bank transfer", "1020", 3), ("Card", "1020", 4), ("Cheque", "1020", 5)]


def seed(apps, schema_editor):
    Account = apps.get_model("ledger", "Account")
    PaymentMethod = apps.get_model("capital", "PaymentMethod")
    for name, code, order in METHODS:
        PaymentMethod.objects.get_or_create(name=name, defaults={"account": Account.objects.get(code=code), "sort_order": order})


class Migration(migrations.Migration):
    dependencies = [("capital", "0001_initial"), ("ledger", "0003_chart_of_accounts")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
