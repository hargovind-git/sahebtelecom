from django import forms
from django.utils import timezone

from apps.capital.forms import DateInput
from apps.capital.models import PaymentMethod
from apps.inventory.forms import VariantChoiceField, variant_choices
from apps.inventory.models import SerialItem
from apps.parties.models import Customer, Supplier

from .models import Buyback


def _methods():
    return PaymentMethod.objects.filter(is_active=True)


class SupplierForm(forms.ModelForm):
    class Meta:
        model = Supplier
        fields = ["name", "phone", "address", "payment_terms_days", "opening_due", "gstin", "notes"]
        labels = {"name": "Supplier name", "phone": "Phone", "address": "Address", "payment_terms_days": "Days of credit",
                  "opening_due": "You already owed them on your start date (₹)", "gstin": "GSTIN (optional)", "notes": "Note (optional)"}
        widgets = {"address": forms.Textarea(attrs={"rows": 2})}


class BillHeaderForm(forms.Form):
    supplier = forms.ModelChoiceField(Supplier.objects.alive(), label="Supplier")
    bill_date = forms.DateField(label="Bill date", widget=DateInput())
    supplier_bill_no = forms.CharField(label="Supplier's bill number (optional)", max_length=40, required=False)
    freight = forms.DecimalField(label="Delivery / transport charges (₹)", max_digits=14, decimal_places=2, min_value=0, required=False,
                                 help_text="Added to the items' cost, so your profit is correct")
    paid_now = forms.DecimalField(label="Paid now (₹)", max_digits=14, decimal_places=2, min_value=0, required=False,
                                  help_text="Leave empty if you will pay later")
    payment_method = forms.ModelChoiceField(_methods(), label="Paid from", required=False)
    note = forms.CharField(label="Note (optional)", max_length=255, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["supplier"].queryset = Supplier.objects.alive()
        self.fields["payment_method"].queryset = _methods()
        self.fields["bill_date"].initial = timezone.localdate()


class BillLineForm(forms.Form):
    variant = VariantChoiceField(variant_choices(), label="Item", required=False)
    qty = forms.IntegerField(label="Qty", min_value=1, required=False)
    unit_price = forms.DecimalField(label="Price per piece (₹)", max_digits=14, decimal_places=2, min_value=0, required=False)
    imeis = forms.CharField(label="IMEIs (one per line)", widget=forms.Textarea(attrs={"rows": 2}), required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["variant"].queryset = variant_choices()

    def clean(self):
        d = super().clean()
        if d.get("variant") and (not d.get("qty") or d.get("unit_price") is None):
            raise forms.ValidationError("Enter quantity and price for this item.")
        return d


BillLineFormSet = forms.formset_factory(BillLineForm, extra=6)


class PayForm(forms.Form):
    paid_on = forms.DateField(label="Date", widget=DateInput())
    amount = forms.DecimalField(label="Amount (₹)", max_digits=14, decimal_places=2, min_value=0.01)
    payment_method = forms.ModelChoiceField(_methods(), label="Paid from")
    reference = forms.CharField(label="UPI ref / cheque no. (optional)", max_length=60, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["payment_method"].queryset = _methods()
        self.fields["paid_on"].initial = timezone.localdate()


class ReturnForm(forms.Form):
    returned_on = forms.DateField(label="Date", widget=DateInput())
    variant = VariantChoiceField(variant_choices(), label="Item")
    qty = forms.IntegerField(label="How many", min_value=1, initial=1)
    serial = forms.ModelChoiceField(SerialItem.objects.filter(status=SerialItem.Status.IN_STOCK), label="Which piece (IMEI items)", required=False)
    credit_amount = forms.DecimalField(label="Supplier will reduce your dues by (₹)", max_digits=14, decimal_places=2, min_value=0.01)
    note = forms.CharField(label="Note (optional)", max_length=255, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["variant"].queryset = variant_choices()
        self.fields["serial"].queryset = SerialItem.objects.filter(status=SerialItem.Status.IN_STOCK).select_related("variant__product")
        self.fields["returned_on"].initial = timezone.localdate()


class BuybackForm(forms.Form):
    bought_on = forms.DateField(label="Date", widget=DateInput())
    seller_name = forms.CharField(label="Seller's name", max_length=120)
    seller_phone = forms.CharField(label="Seller's phone", max_length=15)
    id_type = forms.ChoiceField(label="ID shown", choices=Buyback.IdType.choices)
    id_number_last4 = forms.CharField(label="Last 4 digits of the ID number", min_length=4, max_length=4)
    id_proof = forms.FileField(label="Photo of the ID (optional)", required=False)
    variant = VariantChoiceField(variant_choices(), label="Phone model", help_text="Only models marked 'own IMEI' appear here")
    imei1 = forms.CharField(label="IMEI 1", max_length=20)
    imei2 = forms.CharField(label="IMEI 2 (optional)", max_length=20, required=False)
    condition_notes = forms.CharField(label="Condition (optional)", max_length=255, required=False, help_text="e.g. screen scratched, battery 82%")
    amount = forms.DecimalField(label="Price you paid (₹)", max_digits=14, decimal_places=2, min_value=1)
    payment_method = forms.ModelChoiceField(_methods(), label="Paid from")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["variant"].queryset = variant_choices().filter(product__track_serial=True)
        self.fields["payment_method"].queryset = _methods()
        self.fields["bought_on"].initial = timezone.localdate()

    def clean_id_proof(self):
        f = self.cleaned_data.get("id_proof")
        if f:
            if f.size > 5 * 1024 * 1024:
                raise forms.ValidationError("Photo must be under 5 MB.")
            if not (f.content_type or "").startswith(("image/", "application/pdf")):
                raise forms.ValidationError("Upload a photo or PDF.")
        return f

    def seller(self):
        d = self.cleaned_data
        c, created = Customer.objects.get_or_create(phone=d["seller_phone"].strip(), defaults={"name": d["seller_name"].strip()})
        return c
