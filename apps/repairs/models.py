"""Repair jobs: device intake, work tracking, parts used, customer delivery."""

from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models

from apps.capital.models import PaymentMethod, PostedRecord
from apps.catalogue.models import ProductVariant, Service
from apps.inventory.models import SerialItem
from apps.ledger.models import MONEY
from apps.parties.models import Customer

NON_NEG = [MinValueValidator(Decimal("0"))]


class RepairJob(PostedRecord):
    class JobStatus(models.TextChoices):
        WAITING = "waiting", "Waiting"
        IN_PROGRESS = "in_progress", "In progress"
        READY = "ready", "Ready for pickup"
        DELIVERED = "delivered", "Delivered"
        CANCELLED = "cancelled", "Cancelled"

    number = models.CharField(max_length=30, unique=True)
    opened_on = models.DateField(db_index=True)
    promised_by = models.DateField(null=True, blank=True)
    delivered_on = models.DateField(null=True, blank=True)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="repair_jobs")
    device = models.CharField(max_length=200, help_text="e.g. Redmi Note 12")
    imei = models.CharField(max_length=20, blank=True, help_text="IMEI or serial number of the device")
    reported_problem = models.TextField(help_text="What the customer says is wrong")
    internal_notes = models.TextField(blank=True, help_text="Technician notes (not printed)")
    job_status = models.CharField(max_length=15, choices=JobStatus.choices, default=JobStatus.WAITING)
    estimate = models.DecimalField(**MONEY, default=Decimal("0.00"), validators=NON_NEG, help_text="Quoted price shown to customer")
    deposit = models.DecimalField(**MONEY, default=Decimal("0.00"), validators=NON_NEG, help_text="Advance paid at drop-off")
    deposit_method = models.ForeignKey(PaymentMethod, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    deposit_entry = models.OneToOneField("ledger.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    cogs_entry = models.OneToOneField("ledger.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    labour_total = models.DecimalField(**MONEY, default=Decimal("0.00"))
    parts_total = models.DecimalField(**MONEY, default=Decimal("0.00"))
    total = models.DecimalField(**MONEY, default=Decimal("0.00"))
    cost_total = models.DecimalField(**MONEY, default=Decimal("0.00"))
    assigned_to = models.ForeignKey(
        "core.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="assigned_repairs"
    )

    class Meta:
        ordering = ["-opened_on", "-id"]

    def __str__(self):
        return self.number

    @property
    def balance_due(self):
        if self.job_status == self.JobStatus.DELIVERED:
            return Decimal("0.00")
        return max(self.total - self.deposit, Decimal("0.00"))

    @property
    def profit(self):
        return self.total - self.cost_total


class RepairLine(models.Model):
    job = models.ForeignKey(RepairJob, on_delete=models.PROTECT, related_name="lines")
    service = models.ForeignKey(Service, null=True, blank=True, on_delete=models.PROTECT)
    variant = models.ForeignKey(ProductVariant, null=True, blank=True, on_delete=models.PROTECT)
    serial = models.ForeignKey(SerialItem, null=True, blank=True, on_delete=models.PROTECT)
    description = models.CharField(max_length=200)
    qty = models.PositiveSmallIntegerField(default=1)
    unit_price = models.DecimalField(**MONEY, validators=NON_NEG)
    unit_cost = models.DecimalField(**MONEY, default=Decimal("0.00"))
    line_total = models.DecimalField(**MONEY, default=Decimal("0.00"))
    cost_total = models.DecimalField(**MONEY, default=Decimal("0.00"))

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.job.number} – {self.description}"


class RepairReceipt(PostedRecord):
    """Payment collected at job delivery (or at any point during the repair)."""

    number = models.CharField(max_length=30, unique=True)
    job = models.ForeignKey(RepairJob, on_delete=models.PROTECT, related_name="receipts")
    received_on = models.DateField()
    amount = models.DecimalField(**MONEY, validators=NON_NEG)
    payment_method = models.ForeignKey(PaymentMethod, on_delete=models.PROTECT, related_name="+")
    reference = models.CharField(max_length=100, blank=True)

    class Meta:
        ordering = ["-received_on", "-id"]

    def __str__(self):
        return self.number
