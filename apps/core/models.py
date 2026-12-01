"""Core models: users, business settings, document numbering, audit log, attachments."""

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models, transaction

from .utils import financial_year_label


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        abstract = True


class SoftDeleteQuerySet(models.QuerySet):
    def alive(self):
        return self.filter(deleted_at__isnull=True)


class SoftDeleteModel(models.Model):
    """Master data is never removed from the database, only hidden."""

    is_active = models.BooleanField(default=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    objects = SoftDeleteQuerySet.as_manager()

    class Meta:
        abstract = True

    def soft_delete(self):
        from django.utils import timezone

        self.is_active = False
        self.deleted_at = timezone.now()
        self.save(update_fields=["is_active", "deleted_at"])


class User(AbstractUser):
    """Staff user of the ERP. Online shoppers get a separate model later."""

    phone = models.CharField(max_length=15, blank=True)

    class Meta:
        ordering = ["username"]

    @property
    def role_names(self):
        return [g.name for g in self.groups.all()]

    @property
    def is_owner(self):
        return self.is_superuser or self.groups.filter(name="Owner").exists()


class BusinessSettings(models.Model):
    """Single row holding the shop's profile and tax settings."""

    class GSTScheme(models.TextChoices):
        UNREGISTERED = "unregistered", "Not registered"
        COMPOSITION = "composition", "Composition scheme"
        REGULAR = "regular", "Regular scheme"

    legal_name = models.CharField(max_length=200, default="Saheb Telecom")
    trade_name = models.CharField(max_length=200, default="Saheb Telecom")
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=15, blank=True)
    whatsapp = models.CharField(max_length=15, blank=True)
    email = models.EmailField(blank=True)
    website = models.CharField(max_length=100, default="sahebtelecom.in")
    udyam_number = models.CharField(max_length=30, blank=True)
    gst_scheme = models.CharField(max_length=20, choices=GSTScheme.choices, default=GSTScheme.UNREGISTERED)
    gstin = models.CharField(max_length=15, blank=True)
    state_code = models.CharField(max_length=2, blank=True, help_text="GST state code, e.g. 09 for Uttar Pradesh")
    books_start_date = models.DateField(null=True, blank=True)
    go_live_date = models.DateField(null=True, blank=True)
    invoice_footer = models.TextField(blank=True)
    logo = models.ImageField(upload_to="branding/", blank=True)

    class Meta:
        verbose_name_plural = "business settings"

    def __str__(self):
        return self.trade_name

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    @property
    def gst_enabled(self):
        return self.gst_scheme == self.GSTScheme.REGULAR and bool(self.gstin)


class NumberSeries(models.Model):
    """Gap-free document numbers per Indian financial year, e.g. INV/26-27/00001."""

    doc_type = models.CharField(max_length=20)
    prefix = models.CharField(max_length=10)
    financial_year = models.CharField(max_length=5)
    next_number = models.PositiveIntegerField(default=1)
    padding = models.PositiveSmallIntegerField(default=5)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["doc_type", "financial_year"], name="uniq_series_per_fy"),
        ]

    def __str__(self):
        return f"{self.prefix}/{self.financial_year}"

    PREFIXES = {
        "journal": "JV",
        "sales_invoice": "INV",
        "sales_return": "RET",
        "receipt": "RCT",
        "purchase": "PUR",
        "purchase_return": "DN",
        "payment": "PAY",
        "repair_job": "JOB",
        "expense": "EXP",
        "buyback": "BB",
        "order": "ORD",
    }

    @classmethod
    def next(cls, doc_type: str, on_date) -> str:
        """Reserve the next number. Must run inside the caller's transaction."""
        fy = financial_year_label(on_date)
        with transaction.atomic():
            series, _ = cls.objects.select_for_update().get_or_create(
                doc_type=doc_type,
                financial_year=fy,
                defaults={"prefix": cls.PREFIXES.get(doc_type, doc_type[:3].upper())},
            )
            # Re-lock in case get_or_create created the row without a lock.
            series = cls.objects.select_for_update().get(pk=series.pk)
            number = series.next_number
            series.next_number = number + 1
            series.save(update_fields=["next_number"])
        return f"{series.prefix}/{fy}/{number:0{series.padding}d}"


class AuditLog(models.Model):
    """Append-only record of every change. A database trigger blocks UPDATE and DELETE."""

    class Action(models.TextChoices):
        CREATE = "create"
        UPDATE = "update"
        DELETE = "delete"
        POST = "post"
        REVERSE = "reverse"
        LOGIN = "login"
        LOGIN_FAILED = "login_failed"
        LOGOUT = "logout"
        OTP_SETUP = "otp_setup"

    at = models.DateTimeField(auto_now_add=True, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT)
    username = models.CharField(max_length=150, blank=True)
    action = models.CharField(max_length=20, choices=Action.choices)
    table_name = models.CharField(max_length=100, blank=True)
    record_id = models.CharField(max_length=64, blank=True)
    summary = models.CharField(max_length=255, blank=True)
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField(null=True, blank=True)
    ip = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ["-at"]
        indexes = [models.Index(fields=["table_name", "record_id"])]

    def __str__(self):
        return f"{self.at:%Y-%m-%d %H:%M} {self.username} {self.action} {self.table_name}#{self.record_id}"


class Attachment(TimeStampedModel):
    """A file (bill photo, ID proof, device photo) linked to any record."""

    owner_type = models.CharField(max_length=100)
    owner_id = models.CharField(max_length=64)
    file = models.FileField(upload_to="attachments/%Y/%m/")
    original_name = models.CharField(max_length=255, blank=True)
    mime_type = models.CharField(max_length=100, blank=True)
    size_bytes = models.PositiveIntegerField(default=0)

    class Meta:
        indexes = [models.Index(fields=["owner_type", "owner_id"])]
