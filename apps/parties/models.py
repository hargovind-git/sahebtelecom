"""People the shop deals with: customers and suppliers."""

from decimal import Decimal

from django.core.validators import RegexValidator
from django.db import models

from apps.core.models import SoftDeleteModel, TimeStampedModel
from apps.ledger.models import MONEY

phone_validator = RegexValidator(r"^[0-9+\- ]{6,15}$", "Enter a valid phone number.")


class Customer(TimeStampedModel, SoftDeleteModel):
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=15, unique=True, validators=[phone_validator])
    alt_phone = models.CharField(max_length=15, blank=True, validators=[phone_validator])
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    opening_due = models.DecimalField(
        **MONEY, default=Decimal("0.00"),
        help_text="Udhaar this customer already owed you on your start date (part of the starting balances total)",
    )
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.phone})"


class Supplier(TimeStampedModel, SoftDeleteModel):
    name = models.CharField(max_length=120, unique=True)
    phone = models.CharField(max_length=15, blank=True, validators=[phone_validator])
    address = models.TextField(blank=True)
    gstin = models.CharField(max_length=15, blank=True)
    payment_terms_days = models.PositiveSmallIntegerField(default=0, help_text="Days of credit the supplier gives, 0 = pay at once")
    opening_due = models.DecimalField(
        **MONEY, default=Decimal("0.00"),
        help_text="What you already owed this supplier on your start date (part of the starting balances total)",
    )
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name
