"""Double-entry ledger.

Rules enforced in Python (services.py) AND in PostgreSQL (migration 0002 triggers):
- every journal entry balances (total debit == total credit) and has at least two lines;
- each line is either a debit or a credit, never both, never negative;
- posted entries and their lines are never edited or deleted; a mistake is fixed by a reversing entry;
- nothing can be posted on or before the locked period date.
"""

from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q

MONEY = {"max_digits": 14, "decimal_places": 2}
ZERO = Decimal("0.00")


class Account(models.Model):
    class Type(models.TextChoices):
        ASSET = "asset", "Asset"
        LIABILITY = "liability", "Liability"
        EQUITY = "equity", "Equity"
        INCOME = "income", "Income"
        EXPENSE = "expense", "Expense"

    class Subtype(models.TextChoices):
        CASH = "cash", "Cash in hand"
        BANK = "bank", "Bank / UPI"
        RECEIVABLE = "receivable", "Accounts receivable"
        INVENTORY = "inventory", "Inventory"
        FIXED_ASSET = "fixed_asset", "Fixed asset"
        CONTRA_ASSET = "contra_asset", "Accumulated depreciation"
        OTHER_ASSET = "other_asset", "Other asset"
        PAYABLE = "payable", "Accounts payable"
        ADVANCE = "advance", "Customer advances"
        LOAN = "loan", "Loan"
        TAX = "tax", "Tax"
        CAPITAL = "capital", "Owner capital"
        DRAWINGS = "drawings", "Owner drawings"
        RETAINED = "retained", "Retained earnings"
        OPERATING_INCOME = "operating_income", "Operating income"
        OTHER_INCOME = "other_income", "Other income"
        COGS = "cogs", "Cost of goods sold"
        OPERATING_EXPENSE = "operating_expense", "Operating expense"
        DEPRECIATION = "depreciation", "Depreciation"
        INTEREST = "interest", "Interest"

    code = models.CharField(max_length=10, unique=True)
    name = models.CharField(max_length=120)
    type = models.CharField(max_length=10, choices=Type.choices)
    subtype = models.CharField(max_length=20, choices=Subtype.choices)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="children")
    is_system = models.BooleanField(default=False, help_text="Used by automatic postings; cannot be renamed away or disabled")
    is_active = models.BooleanField(default=True)
    description = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} {self.name}"

    @property
    def is_debit_normal(self) -> bool:
        return self.type in (self.Type.ASSET, self.Type.EXPENSE) or self.subtype == self.Subtype.DRAWINGS


class JournalEntry(models.Model):
    class Status(models.TextChoices):
        POSTED = "posted", "Posted"
        REVERSED = "reversed", "Reversed"

    number = models.CharField(max_length=30, unique=True)
    entry_date = models.DateField(db_index=True)
    narration = models.CharField(max_length=255)
    source_type = models.CharField(max_length=50, blank=True, help_text="e.g. sales_invoice, expense, capital")
    source_id = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.POSTED)
    reversal_of = models.OneToOneField(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="reversed_by"
    )
    posted_at = models.DateTimeField(auto_now_add=True)
    posted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-entry_date", "-id"]
        verbose_name_plural = "journal entries"
        indexes = [models.Index(fields=["source_type", "source_id"])]

    def __str__(self):
        return f"{self.number} {self.entry_date} {self.narration}"

    def delete(self, *args, **kwargs):
        raise PermissionError("Journal entries cannot be deleted. Post a reversal instead.")


class JournalLine(models.Model):
    entry = models.ForeignKey(JournalEntry, on_delete=models.PROTECT, related_name="lines")
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="lines")
    debit = models.DecimalField(**MONEY, default=ZERO)
    credit = models.DecimalField(**MONEY, default=ZERO)
    party_type = models.CharField(max_length=20, blank=True, help_text="customer, supplier, lender")
    party_id = models.CharField(max_length=64, blank=True)
    memo = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(debit__gte=0) & Q(credit__gte=0)
                & ((Q(debit__gt=0) & Q(credit=0)) | (Q(debit=0) & Q(credit__gt=0))),
                name="line_one_side_positive",
            ),
        ]
        indexes = [models.Index(fields=["account", "entry"]), models.Index(fields=["party_type", "party_id"])]

    def __str__(self):
        side = f"Dr {self.debit}" if self.debit else f"Cr {self.credit}"
        return f"{self.account.code} {side}"

    def delete(self, *args, **kwargs):
        raise PermissionError("Journal lines cannot be deleted.")


class PeriodLock(models.Model):
    """Books are closed up to and including `locked_until`. Single row."""

    locked_until = models.DateField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self):
        return f"Locked until {self.locked_until or 'nothing'}"
