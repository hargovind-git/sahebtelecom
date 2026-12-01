"""Stock is a history of movements. A variant's qty_on_hand and stock_value are
running totals of these movements, updated in the same transaction."""

from decimal import Decimal

from django.db import models

from apps.catalogue.models import ProductVariant
from apps.core.models import TimeStampedModel
from apps.ledger.models import MONEY, JournalEntry


class SerialItem(TimeStampedModel):
    """One physical phone or costly item, with its own cost."""

    class Status(models.TextChoices):
        IN_STOCK = "in_stock", "In stock"
        SOLD = "sold", "Sold"
        RETURNED_TO_SUPPLIER = "returned", "Returned to supplier"
        DAMAGED = "damaged", "Damaged / written off"
        USED_IN_REPAIR = "used_in_repair", "Used in a repair"
        REMOVED = "removed", "Removed (entry cancelled)"

    class Condition(models.TextChoices):
        NEW = "new", "New"
        USED = "used", "Used / second-hand"

    variant = models.ForeignKey(ProductVariant, on_delete=models.PROTECT, related_name="serials")
    imei1 = models.CharField(max_length=20, blank=True, db_index=True)
    imei2 = models.CharField(max_length=20, blank=True, db_index=True)
    serial_no = models.CharField(max_length=40, blank=True, db_index=True)
    unit_cost = models.DecimalField(**MONEY)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.IN_STOCK)
    condition = models.CharField(max_length=6, choices=Condition.choices, default=Condition.NEW)
    source_type = models.CharField(max_length=20)
    source_id = models.CharField(max_length=64)

    class Meta:
        ordering = ["-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["imei1"], condition=models.Q(status="in_stock") & ~models.Q(imei1=""), name="imei_once_in_stock"
            ),
        ]

    @property
    def number(self):
        return self.imei1 or self.serial_no

    def __str__(self):
        return f"{self.variant} · {self.number}"


class StockMovement(models.Model):
    class Type(models.TextChoices):
        OPENING = "opening", "Starting stock"
        PURCHASE = "purchase", "Bought from supplier"
        PURCHASE_CANCEL = "purchase_cancel", "Purchase bill cancelled"
        PURCHASE_RETURN = "purchase_return", "Returned to supplier"
        BUYBACK = "buyback", "Bought from customer"
        BUYBACK_CANCEL = "buyback_cancel", "Customer purchase cancelled"
        SALE = "sale", "Sold"
        SALE_RETURN = "sale_return", "Customer returned"
        REPAIR_USE = "repair_use", "Used in repair"
        DAMAGE = "damage", "Damaged / lost"
        FOUND = "found", "Found extra in count"

    variant = models.ForeignKey(ProductVariant, on_delete=models.PROTECT, related_name="movements")
    moved_on = models.DateField(db_index=True)
    type = models.CharField(max_length=20, choices=Type.choices)
    qty = models.IntegerField(help_text="Positive = in, negative = out")
    value = models.DecimalField(**MONEY, help_text="Cost value moved, same sign as qty")
    serial = models.ForeignKey(SerialItem, null=True, blank=True, on_delete=models.PROTECT, related_name="movements")
    source_type = models.CharField(max_length=20, blank=True)
    source_id = models.CharField(max_length=64, blank=True)
    qty_after = models.IntegerField()
    value_after = models.DecimalField(**MONEY)
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-moved_on", "-id"]
        indexes = [models.Index(fields=["source_type", "source_id"])]

    @property
    def unit_cost(self):
        return (abs(self.value) / abs(self.qty)).quantize(Decimal("0.01")) if self.qty else Decimal("0.00")

    def delete(self, *args, **kwargs):
        raise PermissionError("Stock movements cannot be deleted.")


class StockAdjustment(TimeStampedModel):
    class Reason(models.TextChoices):
        DAMAGE = "damage", "Damaged or broken"
        LOST = "lost", "Lost or missing in count"
        FOUND = "found", "Found extra in count"

    variant = models.ForeignKey(ProductVariant, on_delete=models.PROTECT)
    adjusted_on = models.DateField()
    reason = models.CharField(max_length=10, choices=Reason.choices)
    qty = models.PositiveIntegerField()
    serial = models.ForeignKey(SerialItem, null=True, blank=True, on_delete=models.PROTECT)
    value = models.DecimalField(**MONEY, default=Decimal("0.00"))
    note = models.CharField(max_length=255, blank=True)
    journal_entry = models.OneToOneField(JournalEntry, null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-adjusted_on", "-id"]
