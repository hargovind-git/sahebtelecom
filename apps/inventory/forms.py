from django import forms
from django.utils import timezone

from apps.capital.forms import DateInput
from apps.catalogue.models import Brand, Category, Product, ProductVariant

from .models import SerialItem, StockAdjustment


def variant_choices():
    return ProductVariant.objects.alive().select_related("product").order_by("product__name", "name")


class VariantChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, v):
        return f"{v.label} ({v.qty_on_hand} in stock)"


class ProductForm(forms.Form):
    name = forms.CharField(label="Item name", max_length=150, help_text="e.g. boAt Type-C cable 1m, Redmi 13 5G")
    category = forms.ModelChoiceField(Category.objects.alive(), label="Category", required=False)
    new_category = forms.CharField(label="…or a new category", max_length=80, required=False)
    brand = forms.ModelChoiceField(Brand.objects.alive(), label="Brand (optional)", required=False)
    new_brand = forms.CharField(label="…or a new brand", max_length=80, required=False)
    track_serial = forms.BooleanField(label="Every piece has its own IMEI / serial number (phones, costly gadgets)", required=False)
    variant_name = forms.CharField(label="Version", max_length=80, initial="Standard",
                                   help_text="Leave 'Standard' if there is only one version. For phones e.g. 'Black 6/128 GB'")
    sale_price = forms.DecimalField(label="Selling price (₹)", max_digits=14, decimal_places=2, min_value=0)
    mrp = forms.DecimalField(label="MRP (₹, optional)", max_digits=14, decimal_places=2, min_value=0, required=False)
    reorder_level = forms.IntegerField(label="Warn me when stock falls to", min_value=0, initial=2)
    description = forms.CharField(label="Description (optional)", widget=forms.Textarea(attrs={"rows": 3}), required=False)

    def clean(self):
        data = super().clean()
        if not data.get("category") and not data.get("new_category"):
            self.add_error("category", "Choose a category or type a new one.")
        return data

    def save(self, user=None):
        d = self.cleaned_data
        category = d["category"] or Category.objects.get_or_create(name=d["new_category"].strip())[0]
        brand = d["brand"]
        if not brand and d.get("new_brand"):
            brand = Brand.objects.get_or_create(name=d["new_brand"].strip())[0]
        product = Product.objects.create(name=d["name"], category=category, brand=brand, track_serial=d["track_serial"],
                                         description=d["description"], created_by=user, updated_by=user)
        return ProductVariant.objects.create(product=product, name=d["variant_name"] or "Standard", sale_price=d["sale_price"],
                                             mrp=d["mrp"], reorder_level=d["reorder_level"], created_by=user, updated_by=user)


class VariantForm(forms.ModelForm):
    class Meta:
        model = ProductVariant
        fields = ["name", "sale_price", "mrp", "reorder_level", "barcode"]
        labels = {"name": "Version", "sale_price": "Selling price (₹)", "mrp": "MRP (₹)", "reorder_level": "Warn me when stock falls to",
                  "barcode": "Barcode (optional)"}


class AdjustForm(forms.ModelForm):
    variant = VariantChoiceField(variant_choices(), label="Item")
    serial = forms.ModelChoiceField(SerialItem.objects.filter(status=SerialItem.Status.IN_STOCK), required=False,
                                    label="Which piece (IMEI items only)")

    class Meta:
        model = StockAdjustment
        fields = ["variant", "serial", "adjusted_on", "reason", "qty", "note"]
        labels = {"adjusted_on": "Date", "reason": "What happened?", "qty": "How many pieces", "note": "Note (optional)"}
        widgets = {"adjusted_on": DateInput(), "reason": forms.RadioSelect}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["variant"].queryset = variant_choices()
        self.fields["adjusted_on"].initial = timezone.localdate()


class StartingStockForm(forms.Form):
    variant = VariantChoiceField(variant_choices(), label="Item")
    qty = forms.IntegerField(label="How many on the shelf", min_value=1)
    unit_cost = forms.DecimalField(label="What you paid for one (₹)", max_digits=14, decimal_places=2, min_value=0)
    imeis = forms.CharField(label="IMEI numbers, one per line (phones only)", widget=forms.Textarea(attrs={"rows": 3}), required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["variant"].queryset = variant_choices()
