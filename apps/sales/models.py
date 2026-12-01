"""Selling: bills (invoices), money received from customers, and customer returns."""

from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models

from apps.capital.models import PaymentMethod, PostedRecord
from apps.catalogue.models import ProductVariant, Service
from apps.inventory.models import SerialItem
from apps.ledger.models import MONEY
from apps.parties.models import Customer

NON_NEG = [MinValueValidator(Decimal("0"))]


class SalesInvoice(PostedRecord):
    class Channel(models.TextChoices):
        COUNTER = "counter", "Shop counter"
        REPAIR = "repair", "Repair"
        ONLINE = "online", "Online order"

    number = models.CharField(max_length=30, unique=True)
    invoice_date = models.DateField(db_index=True)
    customer = models.ForeignKey(Customer, null=True, blank=True, on_delete=models.PROTECT, related_name="invoices")
    channel = models.CharField(max_length=10, choices=Channel.choices, default=Channel.COUNTER)
    items_total = models.DecimalField(**MONEY, default=Decimal("0.00"), help_text="After line discounts")
    bill_discount = models.DecimalField(**MONEY, default=Decimal("0.00"), validators=NON_NEG)
    round_off = models.DecimalField(**MONEY, default=Decimal("0.00"))
    total = models.DecimalField(**MONEY, default=Decimal("0.00"))
    paid_at_sale = models.DecimalField(**MONEY, default=Decimal("0.00"))
    cost_total = models.DecimalField(**MONEY, default=Decimal("0.00"))
    cogs_entry = models.OneToOneField("ledger.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-invoice_date", "-id"]

    def __str__(self):
        return self.number

    @property
    def profit(self):
        return self.total - self.cost_total


class SalesLine(models.Model):
    invoice = models.ForeignKey(SalesInvoice, on_delete=models.PROTECT, related_name="lines")
    variant = models.ForeignKey(ProductVariant, null=True, blank=True, on_delete=models.PROTECT)
    service = models.ForeignKey(Service, null=True, blank=True, on_delete=models.PROTECT)
    description = models.CharField(max_length=200)
    serial = models.ForeignKey(SerialItem, null=True, blank=True, on_delete=models.PROTECT)
    qty = models.PositiveIntegerField()
    unit_price = models.DecimalField(**MONEY, validators=NON_NEG)
    discount = models.DecimalField(**MONEY, default=Decimal("0.00"), validators=NON_NEG)
    line_total = models.DecimalField(**MONEY)
    unit_cost = models.DecimalField(**MONEY, default=Decimal("0.00"), help_text="Cost frozen at the time of sale")
    cost_total = models.DecimalField(**MONEY, default=Decimal("0.00"))
    returned_qty = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(variant__isnull=False) | models.Q(service__isnull=False), name="line_has_item_or_service"),
        ]


class CustomerReceipt(PostedRecord):
    number = models.CharField(max_length=30, unique=True)
    customer = models.ForeignKey(Customer, null=True, blank=True, on_delete=models.PROTECT, related_name="receipts")
    invoice = models.ForeignKey(SalesInvoice, null=True, blank=True, on_delete=models.PROTECT, related_name="receipts")
    received_on = models.DateField()
    amount = models.DecimalField(**MONEY)
    payment_method = models.ForeignKey(PaymentMethod, on_delete=models.PROTECT)
    reference = models.CharField(max_length=60, blank=True)

    class Meta:
        ordering = ["-received_on", "-id"]


class SalesReturn(PostedRecord):
    class Restock(models.TextChoices):
        GOOD = "good", "Back on the shelf"
        DAMAGED = "damaged", "Damaged, cannot be sold"

    number = models.CharField(max_length=30, unique=True)
    line = models.ForeignKey(SalesLine, on_delete=models.PROTECT, related_name="returns")
    returned_on = models.DateField()
    qty = models.PositiveIntegerField()
    refund_amount = models.DecimalField(**MONEY, validators=NON_NEG)
    refund_method = models.ForeignKey(PaymentMethod, null=True, blank=True, on_delete=models.PROTECT,
                                      help_text="Empty = reduce the customer's udhaar instead of paying back")
    restock = models.CharField(max_length=8, choices=Restock.choices, default=Restock.GOOD)
    cost_value = models.DecimalField(**MONEY, default=Decimal("0.00"))
    reason = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-returned_on", "-id"]
