"""Owner capital, drawings, loans, investments and opening balances.

Each record posts exactly one journal entry through apps.ledger.services and keeps a
link to it. Records are never deleted; cancelling one posts a reversal.
"""

from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models

from apps.core.models import TimeStampedModel
from apps.ledger.models import MONEY, Account, JournalEntry

POSITIVE = [MinValueValidator(Decimal("0.01"))]


class PaymentMethod(models.Model):
    """How money moved (Cash, UPI, Bank transfer...) and which ledger account it hits."""

    name = models.CharField(max_length=40, unique=True)
    account = models.ForeignKey(Account, on_delete=models.PROTECT, limit_choices_to={"subtype__in": ["cash", "bank"]})
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name


class PostedRecord(TimeStampedModel):
    """Common fields for every record that posts to the ledger."""

    class Status(models.TextChoices):
        POSTED = "posted", "Posted"
        CANCELLED = "cancelled", "Cancelled"

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.POSTED)
    journal_entry = models.OneToOneField(JournalEntry, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    cancel_reason = models.CharField(max_length=255, blank=True)

    class Meta:
        abstract = True

    @property
    def is_cancelled(self):
        return self.status == self.Status.CANCELLED


class CapitalTransaction(PostedRecord):
    class Type(models.TextChoices):
        INITIAL = "initial", "Money put in to start the shop"
        ADDITIONAL = "additional", "More money put in later"
        DRAWING = "drawing", "Money taken out for personal use"

    type = models.CharField(max_length=12, choices=Type.choices)
    txn_date = models.DateField()
    amount = models.DecimalField(**MONEY, validators=POSITIVE)
    payment_method = models.ForeignKey(PaymentMethod, on_delete=models.PROTECT)
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-txn_date", "-id"]

    def __str__(self):
        return f"{self.get_type_display()} ₹{self.amount} on {self.txn_date}"


class Loan(TimeStampedModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        CLOSED = "closed", "Closed"

    lender = models.CharField(max_length=120)
    principal = models.DecimalField(**MONEY, validators=POSITIVE, help_text="Total loan amount approved by the lender")
    interest_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"), help_text="Interest % per year, for example 12")
    start_date = models.DateField()
    tenure_months = models.PositiveSmallIntegerField(null=True, blank=True)
    emi_amount = models.DecimalField(**MONEY, null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["status", "-start_date"]

    def __str__(self):
        return f"{self.lender} (₹{self.principal})"


class LoanTransaction(PostedRecord):
    class Type(models.TextChoices):
        DISBURSEMENT = "disbursement", "Loan money received"
        REPAYMENT = "repayment", "EMI or repayment paid"

    loan = models.ForeignKey(Loan, on_delete=models.PROTECT, related_name="transactions")
    type = models.CharField(max_length=12, choices=Type.choices)
    txn_date = models.DateField()
    principal_part = models.DecimalField(**MONEY, default=Decimal("0.00"), validators=[MinValueValidator(Decimal("0"))])
    interest_part = models.DecimalField(**MONEY, default=Decimal("0.00"), validators=[MinValueValidator(Decimal("0"))])
    payment_method = models.ForeignKey(PaymentMethod, on_delete=models.PROTECT)
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-txn_date", "-id"]

    @property
    def total(self):
        return self.principal_part + self.interest_part

    def __str__(self):
        return f"{self.get_type_display()} ₹{self.total} on {self.txn_date}"


class Investment(PostedRecord):
    """Money put into long-lived things: setup, equipment, furniture, expansion, initial stock."""

    class Category(models.TextChoices):
        INITIAL_SETUP = "initial_setup", "Initial shop setup"
        EQUIPMENT = "equipment", "Equipment and tools"
        FURNITURE = "furniture", "Furniture and fittings"
        INFRASTRUCTURE = "infrastructure", "Infrastructure"
        EXPANSION = "expansion", "Business expansion"
        STOCK = "stock", "Initial stock"

    class FundedBy(models.TextChoices):
        OWNER = "owner", "I paid from my own pocket"
        BUSINESS = "business", "The shop paid from its cash, bank or UPI"

    # Ledger account each category is recorded in.
    ASSET_ACCOUNT = {
        "initial_setup": "1520",
        "equipment": "1500",
        "furniture": "1510",
        "infrastructure": "1520",
        "expansion": "1520",
        "stock": "1200",
    }

    name = models.CharField(max_length=120)
    category = models.CharField(max_length=20, choices=Category.choices)
    invest_date = models.DateField()
    amount = models.DecimalField(**MONEY, validators=POSITIVE)
    funded_by = models.CharField(max_length=10, choices=FundedBy.choices)
    payment_method = models.ForeignKey(
        PaymentMethod, null=True, blank=True, on_delete=models.PROTECT, help_text="Only when the shop paid"
    )
    useful_life_months = models.PositiveSmallIntegerField(
        null=True, blank=True, help_text="Roughly how many months it will be useful, for example 60 for 5 years. Leave empty for stock."
    )
    business_line_tag = models.SlugField(
        max_length=40, blank=True, help_text="Optional short name such as laptop-repair, to see later how much this investment earned"
    )
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-invest_date", "-id"]

    def __str__(self):
        return f"{self.name} ₹{self.amount}"


class OpeningBalance(PostedRecord):
    """The shop's real balances on the go-live date. Posted once; the difference
    against what the books already hold goes to Retained earnings (profit kept in
    the business before the ERP started)."""

    as_of = models.DateField(help_text="The day you start using this system for daily work")
    cash = models.DecimalField(**MONEY, default=Decimal("0.00"), help_text="Cash in the shop's drawer")
    bank = models.DecimalField(**MONEY, default=Decimal("0.00"), help_text="Balance in the shop's bank account")
    upi_wallet = models.DecimalField(**MONEY, default=Decimal("0.00"), help_text="Balance in UPI or wallet apps, if kept separately")
    stock_value = models.DecimalField(**MONEY, default=Decimal("0.00"), help_text="What you paid for all items now on the shelf")
    customer_dues = models.DecimalField(**MONEY, default=Decimal("0.00"), help_text="Money customers still owe you (udhaar)")
    supplier_dues = models.DecimalField(**MONEY, default=Decimal("0.00"), help_text="Money you still owe suppliers")
    customer_advances = models.DecimalField(**MONEY, default=Decimal("0.00"), help_text="Advance money customers gave for repairs not yet delivered")
    retained_earnings = models.DecimalField(**MONEY, default=Decimal("0.00"), editable=False)

    class Meta:
        ordering = ["-as_of"]

    def __str__(self):
        return f"Opening balances as of {self.as_of}"

