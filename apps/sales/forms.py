from django import forms
from django.utils import timezone

from apps.capital.forms import DateInput
from apps.capital.models import PaymentMethod
from apps.catalogue.models import Service
from apps.inventory.forms import VariantChoiceField, variant_choices
from apps.parties.models import Customer

from .models import SalesReturn


def _methods():
    return PaymentMethod.objects.filter(is_active=True)


class BillForm(forms.Form):
    invoice_date = forms.DateField(label="Date", widget=DateInput())
    customer_phone = forms.CharField(label="Customer phone (optional)", max_length=15, required=False,
                                     help_text="Needed if anything is left unpaid (udhaar)")
    customer_name = forms.CharField(label="Customer name", max_length=120, required=False)
    bill_discount = forms.DecimalField(label="Discount on the whole bill (₹)", max_digits=14, decimal_places=2, min_value=0, required=False)
    reference = forms.CharField(label="UPI / card reference (optional)", max_length=60, required=False)
    note = forms.CharField(label="Note on the bill (optional)", max_length=255, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["invoice_date"].initial = timezone.localdate()
        self.methods = list(_methods())
        for m in self.methods:
            self.fields[f"pay_{m.pk}"] = forms.DecimalField(label=f"Paid by {m.name} (₹)", max_digits=14, decimal_places=2, min_value=0, required=False)

    def payment_fields(self):
        return [self[f"pay_{m.pk}"] for m in self.methods]

    def header_fields(self):
        return [self[n] for n in ("invoice_date", "customer_phone", "customer_name", "bill_discount", "note")]

    def clean(self):
        d = super().clean()
        if d.get("customer_phone") and not d.get("customer_name") and not Customer.objects.filter(phone=d["customer_phone"].strip()).exists():
            self.add_error("customer_name", "New customer: enter their name.")
        return d

    def customer(self):
        phone = (self.cleaned_data.get("customer_phone") or "").strip()
        if not phone:
            return None
        c, created = Customer.objects.get_or_create(phone=phone, defaults={"name": self.cleaned_data["customer_name"].strip()})
        return c

    def payments(self):
        ref = self.cleaned_data.get("reference", "")
        return [(m, self.cleaned_data.get(f"pay_{m.pk}") or 0, ref) for m in self.methods]


class BillRowForm(forms.Form):
    variant = VariantChoiceField(variant_choices(), label="Item", required=False)
    service = forms.ModelChoiceField(Service.objects.alive(), label="or repair work", required=False)
    imei = forms.CharField(label="IMEI (phones)", max_length=20, required=False)
    qty = forms.IntegerField(label="Qty", min_value=1, initial=1, required=False)
    unit_price = forms.DecimalField(label="Price (₹)", max_digits=14, decimal_places=2, min_value=0, required=False,
                                    help_text="Empty = normal price")
    discount = forms.DecimalField(label="Discount (₹)", max_digits=14, decimal_places=2, min_value=0, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["variant"].queryset = variant_choices().filter(qty_on_hand__gt=0)
        self.fields["service"].queryset = Service.objects.alive()

    def clean(self):
        d = super().clean()
        if d.get("variant") and d.get("service"):
            raise forms.ValidationError("Choose an item or repair work on a row, not both.")
        return d


BillRowFormSet = forms.formset_factory(BillRowForm, extra=6)


class ReceiveForm(forms.Form):
    received_on = forms.DateField(label="Date", widget=DateInput())
    amount = forms.DecimalField(label="Amount received (₹)", max_digits=14, decimal_places=2, min_value=0.01)
    payment_method = forms.ModelChoiceField(_methods(), label="Received by")
    reference = forms.CharField(label="Reference (optional)", max_length=60, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["payment_method"].queryset = _methods()
        self.fields["received_on"].initial = timezone.localdate()


class ReturnForm(forms.Form):
    line = forms.ChoiceField(label="Which item")
    qty = forms.IntegerField(label="How many", min_value=1, initial=1)
    refund_amount = forms.DecimalField(label="Money back (₹)", max_digits=14, decimal_places=2, min_value=0)
    refund_method = forms.ModelChoiceField(_methods(), label="Paid back by", required=False,
                                           help_text="Leave empty to reduce the customer's udhaar instead")
    restock = forms.ChoiceField(label="Item condition", choices=SalesReturn.Restock.choices, widget=forms.RadioSelect, initial="good")
    returned_on = forms.DateField(label="Date", widget=DateInput())
    reason = forms.CharField(label="Reason (optional)", max_length=255, required=False)

    def __init__(self, *args, invoice=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["line"].choices = [(l.pk, f"{l.description} ({l.qty - l.returned_qty} can be returned)")
                                       for l in invoice.lines.all() if l.qty > l.returned_qty]
        self.fields["refund_method"].queryset = _methods()
        self.fields["returned_on"].initial = timezone.localdate()


class CustomerForm(forms.ModelForm):
    class Meta:
        model = Customer
        fields = ["name", "phone", "alt_phone", "address", "opening_due", "notes"]
        labels = {"name": "Name", "phone": "Phone", "alt_phone": "Other phone (optional)", "address": "Address (optional)",
                  "opening_due": "Old udhaar on your start date (₹)", "notes": "Note (optional)"}
        widgets = {"address": forms.Textarea(attrs={"rows": 2})}
