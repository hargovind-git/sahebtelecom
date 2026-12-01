from decimal import Decimal

from django import forms
from django.utils import timezone

from apps.capital.forms import DateInput
from apps.capital.models import PaymentMethod
from apps.catalogue.models import Service
from apps.inventory.forms import VariantChoiceField, variant_choices
from apps.parties.models import Customer

from .models import RepairJob


def _methods():
    return PaymentMethod.objects.filter(is_active=True)


class JobForm(forms.Form):
    opened_on = forms.DateField(label="Date received", widget=DateInput())
    promised_by = forms.DateField(label="Promise date (optional)", widget=DateInput(), required=False,
                                  help_text="When you told the customer it will be ready")
    customer_phone = forms.CharField(label="Customer phone", max_length=15,
                                     help_text="We'll look up or create the customer by phone number")
    customer_name = forms.CharField(label="Customer name", max_length=120, required=False,
                                    help_text="Required for a new customer")
    device = forms.CharField(label="Device", max_length=200, help_text="e.g. Redmi Note 12 (Black)")
    imei = forms.CharField(label="IMEI / serial (optional)", max_length=20, required=False)
    reported_problem = forms.CharField(label="Problem reported by customer", widget=forms.Textarea(attrs={"rows": 2}))
    estimate = forms.DecimalField(label="Quoted price (₹)", max_digits=14, decimal_places=2, min_value=0, required=False,
                                  help_text="Shown to the customer; can update as you go")
    deposit = forms.DecimalField(label="Advance collected (₹)", max_digits=14, decimal_places=2, min_value=0, required=False)
    deposit_method = forms.ModelChoiceField(_methods(), label="Collected by", required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["opened_on"].initial = timezone.localdate()
        self.fields["deposit_method"].queryset = _methods()

    def clean(self):
        d = super().clean()
        phone = (d.get("customer_phone") or "").strip()
        if phone and not d.get("customer_name") and not Customer.objects.filter(phone=phone).exists():
            self.add_error("customer_name", "New customer: enter their name.")
        deposit = d.get("deposit") or Decimal("0")
        method = d.get("deposit_method")
        if deposit > 0 and not method:
            self.add_error("deposit_method", "Choose how the advance was paid.")
        return d

    def customer(self):
        phone = (self.cleaned_data["customer_phone"] or "").strip()
        c, _ = Customer.objects.get_or_create(phone=phone, defaults={"name": self.cleaned_data.get("customer_name", "").strip()})
        return c


class JobLineForm(forms.Form):
    service = forms.ModelChoiceField(Service.objects.alive(), label="Labour / service", required=False)
    variant = VariantChoiceField(variant_choices(), label="Part used (from stock)", required=False)
    qty = forms.IntegerField(label="Qty", min_value=1, initial=1, required=False)
    unit_price = forms.DecimalField(label="Charge to customer (₹)", max_digits=14, decimal_places=2, min_value=0, required=False,
                                    help_text="Empty = default price")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["variant"].queryset = variant_choices().filter(qty_on_hand__gt=0)
        self.fields["service"].queryset = Service.objects.alive()

    def clean(self):
        d = super().clean()
        if d.get("variant") and d.get("service"):
            raise forms.ValidationError("Choose a part or a service, not both.")
        return d


JobLineFormSet = forms.formset_factory(JobLineForm, extra=4)


class StatusForm(forms.Form):
    job_status = forms.ChoiceField(label="New status", choices=[
        (RepairJob.JobStatus.WAITING.value, "Waiting"),
        (RepairJob.JobStatus.IN_PROGRESS.value, "In progress"),
        (RepairJob.JobStatus.READY.value, "Ready for pickup"),
    ])


class DeliverForm(forms.Form):
    delivered_on = forms.DateField(label="Delivery date", widget=DateInput())
    payment_method = forms.ModelChoiceField(_methods(), label="Balance paid by", required=False)
    payment_reference = forms.CharField(label="Reference (optional)", max_length=60, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["payment_method"].queryset = _methods()
        self.fields["delivered_on"].initial = timezone.localdate()


class CancelForm(forms.Form):
    reason = forms.CharField(label="Reason for cancelling", max_length=255, widget=forms.Textarea(attrs={"rows": 2}))
