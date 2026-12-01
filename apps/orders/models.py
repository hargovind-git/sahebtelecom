from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models

from apps.catalogue.models import ProductVariant
from apps.ledger.models import MONEY

POSITIVE = [MinValueValidator(Decimal("0.01"))]
NON_NEG = [MinValueValidator(Decimal("0"))]


class OnlineOrder(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending – waiting for confirmation"
        CONFIRMED = "confirmed", "Confirmed – we'll prepare it"
        DISPATCHED = "dispatched", "Dispatched – on its way"
        DELIVERED = "delivered", "Delivered"
        CANCELLED = "cancelled", "Cancelled"

    class PaymentType(models.TextChoices):
        COD = "cod", "Cash on delivery"
        UPI = "upi", "UPI / bank transfer"

    number = models.CharField(max_length=30, unique=True, blank=True)
    placed_at = models.DateTimeField(auto_now_add=True, db_index=True)

    customer_name = models.CharField(max_length=120)
    customer_phone = models.CharField(max_length=15)
    customer_address = models.TextField()
    customer_note = models.CharField(max_length=255, blank=True)

    payment_type = models.CharField(max_length=10, choices=PaymentType.choices, default=PaymentType.COD)
    total = models.DecimalField(**MONEY, default=Decimal("0.00"), validators=NON_NEG)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True)
    staff_note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-placed_at"]

    def __str__(self):
        return self.number or f"Order #{self.pk}"


class OnlineOrderLine(models.Model):
    order = models.ForeignKey(OnlineOrder, on_delete=models.PROTECT, related_name="lines")
    variant = models.ForeignKey(ProductVariant, on_delete=models.PROTECT, related_name="+")
    qty = models.PositiveIntegerField()
    unit_price = models.DecimalField(**MONEY, validators=NON_NEG)
    line_total = models.DecimalField(**MONEY, validators=NON_NEG)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return f"{self.variant.label} × {self.qty}"
