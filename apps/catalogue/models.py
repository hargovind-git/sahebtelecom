"""What the shop sells: products (with variants) and repair services."""

from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models
from django.utils.text import slugify

from apps.core.models import SoftDeleteModel, TimeStampedModel
from apps.ledger.models import MONEY

NON_NEGATIVE = [MinValueValidator(Decimal("0"))]


class Category(TimeStampedModel, SoftDeleteModel):
    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(max_length=90, unique=True, blank=True)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="children")
    show_online = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "name"]
        verbose_name_plural = "categories"

    def save(self, *args, **kwargs):
        self.slug = self.slug or slugify(self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.parent} › {self.name}" if self.parent_id else self.name


class Brand(TimeStampedModel, SoftDeleteModel):
    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(max_length=90, unique=True, blank=True)

    class Meta:
        ordering = ["name"]

    def save(self, *args, **kwargs):
        self.slug = self.slug or slugify(self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Product(TimeStampedModel, SoftDeleteModel):
    name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=170, unique=True, blank=True)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="products")
    brand = models.ForeignKey(Brand, null=True, blank=True, on_delete=models.PROTECT, related_name="products")
    description = models.TextField(blank=True)
    track_serial = models.BooleanField(
        default=False, help_text="Tick for phones and costly items: every piece gets its own IMEI or serial number"
    )
    hsn_code = models.CharField(max_length=10, blank=True, help_text="Only needed after GST registration")
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"), validators=NON_NEGATIVE)
    show_online = models.BooleanField(default=False)

    class Meta:
        ordering = ["name"]

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name)[:150] or "product"
            slug, n = base, 2
            while Product.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug, n = f"{base}-{n}", n + 1
            self.slug = slug
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class ProductVariant(TimeStampedModel, SoftDeleteModel):
    """A sellable item. Stock and prices live here. Products with one version have one variant."""

    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="variants")
    name = models.CharField(max_length=80, default="Standard", help_text="e.g. Black 128 GB, or Standard")
    sku = models.CharField(max_length=40, unique=True, blank=True, help_text="Your short code; filled in for you if empty")
    barcode = models.CharField(max_length=40, blank=True)
    sale_price = models.DecimalField(**MONEY, default=Decimal("0.00"), validators=NON_NEGATIVE)
    mrp = models.DecimalField(**MONEY, null=True, blank=True, validators=NON_NEGATIVE)
    online_price = models.DecimalField(**MONEY, null=True, blank=True, validators=NON_NEGATIVE)
    reorder_level = models.PositiveIntegerField(default=0, help_text="Warn me when stock falls to this number")
    # Maintained only by apps.inventory.services; never edited by hand.
    qty_on_hand = models.IntegerField(default=0, editable=False)
    stock_value = models.DecimalField(**MONEY, default=Decimal("0.00"), editable=False)

    class Meta:
        ordering = ["product__name", "name"]
        constraints = [
            models.CheckConstraint(condition=models.Q(qty_on_hand__gte=0), name="variant_stock_not_negative"),
            models.CheckConstraint(condition=models.Q(stock_value__gte=0), name="variant_value_not_negative"),
        ]

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.sku:
            self.sku = f"ST{self.pk:05d}"
            super().save(update_fields=["sku"])

    @property
    def avg_cost(self) -> Decimal:
        if self.qty_on_hand <= 0:
            return Decimal("0.00")
        return (self.stock_value / self.qty_on_hand).quantize(Decimal("0.01"))

    @property
    def is_low(self) -> bool:
        return self.qty_on_hand <= self.reorder_level

    @property
    def label(self) -> str:
        return self.product.name if self.name == "Standard" else f"{self.product.name} – {self.name}"

    def __str__(self):
        return self.label


class Service(TimeStampedModel, SoftDeleteModel):
    """Repair work the shop charges for (labour)."""

    name = models.CharField(max_length=120, unique=True)
    default_price = models.DecimalField(**MONEY, default=Decimal("0.00"), validators=NON_NEGATIVE)
    warranty_days = models.PositiveSmallIntegerField(default=0)
    sac_code = models.CharField(max_length=10, blank=True)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"), validators=NON_NEGATIVE)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name
