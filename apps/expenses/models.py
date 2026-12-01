"""Day-to-day shop running costs: rent, salary, electricity, internet and similar."""

from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models

from apps.capital.models import PaymentMethod, PostedRecord
from apps.ledger.models import MONEY

POSITIVE = [MinValueValidator(Decimal("0.01"))]


class Expense(PostedRecord):
    CATEGORIES = [
        ("6010", "Rent"),
        ("6020", "Electricity"),
        ("6030", "Internet and phone bill"),
        ("6040", "Salary and wages"),
        ("6050", "Transport"),
        ("6060", "Repairs and maintenance"),
        ("6070", "Marketing and advertising"),
        ("6080", "Bank and UPI charges"),
        ("6190", "Other expenses"),
    ]

    number = models.CharField(max_length=30, unique=True, blank=True)
    expense_date = models.DateField(db_index=True)
    category = models.CharField(max_length=4, choices=CATEGORIES)
    amount = models.DecimalField(**MONEY, validators=POSITIVE)
    payment_method = models.ForeignKey(PaymentMethod, on_delete=models.PROTECT, related_name="+")
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-expense_date", "-id"]

    def __str__(self):
        return f"{self.get_category_display()} ₹{self.amount} on {self.expense_date}"
