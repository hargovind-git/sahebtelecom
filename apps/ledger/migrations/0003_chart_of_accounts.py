"""Starting chart of accounts for Saheb Telecom. More accounts can be added in the app;
these system accounts are used by automatic postings."""

from django.db import migrations

A, L, E, I, X = "asset", "liability", "equity", "income", "expense"

ACCOUNTS = [
    # code, name, type, subtype
    ("1010", "Cash in hand", A, "cash"),
    ("1020", "Bank account", A, "bank"),
    ("1030", "UPI / payment wallet", A, "bank"),
    ("1100", "Accounts receivable (customer dues)", A, "receivable"),
    ("1200", "Inventory (stock)", A, "inventory"),
    ("1300", "Input GST", A, "tax"),
    ("1500", "Fixed assets: equipment", A, "fixed_asset"),
    ("1510", "Fixed assets: furniture and fittings", A, "fixed_asset"),
    ("1520", "Fixed assets: shop infrastructure", A, "fixed_asset"),
    ("1590", "Accumulated depreciation", A, "contra_asset"),
    ("2010", "Accounts payable (supplier dues)", L, "payable"),
    ("2100", "Customer advances", L, "advance"),
    ("2200", "Loans payable", L, "loan"),
    ("2300", "Output GST payable", L, "tax"),
    ("3010", "Owner capital", E, "capital"),
    ("3020", "Owner drawings", E, "drawings"),
    ("3030", "Retained earnings", E, "retained"),
    ("3040", "Opening balance equity", E, "capital"),
    ("4010", "Sales: phones and accessories", I, "operating_income"),
    ("4020", "Repair labour income", I, "operating_income"),
    ("4030", "Repair parts income", I, "operating_income"),
    ("4040", "Delivery charges collected", I, "operating_income"),
    ("4090", "Other income", I, "other_income"),
    ("5010", "Cost of goods sold: products", X, "cogs"),
    ("5020", "Cost of goods sold: repair parts", X, "cogs"),
    ("6010", "Rent", X, "operating_expense"),
    ("6020", "Electricity", X, "operating_expense"),
    ("6030", "Internet and phone", X, "operating_expense"),
    ("6040", "Salary and wages", X, "operating_expense"),
    ("6050", "Transport", X, "operating_expense"),
    ("6060", "Repairs and maintenance", X, "operating_expense"),
    ("6070", "Marketing", X, "operating_expense"),
    ("6080", "Bank and UPI charges", X, "operating_expense"),
    ("6100", "Stock loss and damage", X, "operating_expense"),
    ("6110", "Discounts given", X, "operating_expense"),
    ("6190", "Miscellaneous expenses", X, "operating_expense"),
    ("6500", "Depreciation", X, "depreciation"),
    ("6600", "Loan interest", X, "interest"),
]

INACTIVE_UNTIL_GST = {"1300", "2300"}


def seed(apps, schema_editor):
    Account = apps.get_model("ledger", "Account")
    for code, name, type_, subtype in ACCOUNTS:
        Account.objects.update_or_create(
            code=code,
            defaults={"name": name, "type": type_, "subtype": subtype, "is_system": True, "is_active": code not in INACTIVE_UNTIL_GST},
        )


class Migration(migrations.Migration):
    dependencies = [("ledger", "0002_integrity_triggers")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
