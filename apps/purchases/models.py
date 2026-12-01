"""Buying stock: supplier bills, payments to suppliers, returns, and buying old phones from customers."""

from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models

from apps.capital.models import PaymentMethod, PostedRecord
from apps.catalogue.models import ProductVariant
from apps.inventory.models import SerialItem
from apps.ledger.models import MONEY
from apps.parties.models import Customer, Supplier

POSITIVE = [MinValueValidator(Decimal("0.01"))]


class PurchaseBill(PostedRecord):
    number = models.CharField(max_length=30, unique=True)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="bills")
    supplier_bill_no = models.CharField(max_length=40, blank=True)
    bill_date = models.DateField()
    freight = models.DecimalField(**MONEY, default=Decimal("0.00"), validators=[MinValueValidator(Decimal("0"))],
                                  help_text="Delivery or transport charges on this bill; spread over the items' cost")
    items_total = models.DecimalField(**MONEY, default=Decimal("0.00"))
    total = models.DecimalField(**MONEY, default=Decimal("0.00"))
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-bill_date", "-id"]

    def __str__(self):
        return f"{self.number} · {self.supplier}"


class PurchaseLine(models.Model):
    bill = models.ForeignKey(PurchaseBill, on_delete=models.PROTECT, related_name="lines")
    variant = models.ForeignKey(ProductVariant, on_delete=models.PROTECT)
    qty = models.PositiveIntegerField()
    unit_price = models.DecimalField(**MONEY, help_text="Price per piece on the supplier's bill")
    landed_unit_cost = models.DecimalField(**MONEY, help_text="Price per piece including its share of freight")
    line_total = models.DecimalField(**MONEY)
    serials = models.ManyToManyField(SerialItem, blank=True)

    class Meta:
        ordering = ["id"]


class SupplierPayment(PostedRecord):
    number = models.CharField(max_length=30, unique=True)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="payments")
    paid_on = models.DateField()
    amount = models.DecimalField(**MONEY, validators=POSITIVE)
    payment_method = models.ForeignKey(PaymentMethod, on_delete=models.PROTECT)
    reference = models.CharField(max_length=60, blank=True, help_text="UPI reference, cheque number, etc.")
    bill = models.ForeignKey(PurchaseBill, null=True, blank=True, on_delete=models.PROTECT, related_name="payments")
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-paid_on", "-id"]


class PurchaseReturn(PostedRecord):
    number = models.CharField(max_length=30, unique=True)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="returns")
    returned_on = models.DateField()
    variant = models.ForeignKey(ProductVariant, on_delete=models.PROTECT)
    qty = models.PositiveIntegerField()
    serial = models.ForeignKey(SerialItem, null=True, blank=True, on_delete=models.PROTECT)
    credit_amount = models.DecimalField(**MONEY, validators=POSITIVE, help_text="Amount the supplier will reduce from your dues")
    cost_value = models.DecimalField(**MONEY, default=Decimal("0.00"))
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-returned_on", "-id"]


class Buyback(PostedRecord):
    """An old phone bought from a customer. ID proof is recorded to avoid buying stolen phones."""

    class IdType(models.TextChoices):
        AADHAAR = "aadhaar", "Aadhaar"
        VOTER = "voter", "Voter ID"
        DL = "dl", "Driving licence"
        PAN = "pan", "PAN card"
        OTHER = "other", "Other"

    number = models.CharField(max_length=30, unique=True)
    bought_on = models.DateField()
    seller = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="buybacks")
    id_type = models.CharField(max_length=10, choices=IdType.choices)
    id_number_last4 = models.CharField(max_length=4, help_text="Only the last 4 digits are stored")
    id_proof = models.FileField(upload_to="private/id-proofs/%Y/%m/", blank=True)
    variant = models.ForeignKey(ProductVariant, on_delete=models.PROTECT)
    serial = models.OneToOneField(SerialItem, null=True, blank=True, on_delete=models.PROTECT, related_name="buyback")
    condition_notes = models.CharField(max_length=255, blank=True)
    amount = models.DecimalField(**MONEY, validators=POSITIVE)
    payment_method = models.ForeignKey(PaymentMethod, on_delete=models.PROTECT)

    class Meta:
        ordering = ["-bought_on", "-id"]
