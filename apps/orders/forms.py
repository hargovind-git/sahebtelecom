from django import forms

from .models import OnlineOrder


class CheckoutForm(forms.Form):
    customer_name = forms.CharField(
        label="Your name",
        max_length=120,
        widget=forms.TextInput(attrs={"placeholder": "e.g. Rahul Sharma"}),
    )
    customer_phone = forms.CharField(
        label="Mobile number",
        max_length=15,
        widget=forms.TextInput(attrs={"placeholder": "10-digit number", "inputmode": "tel"}),
    )
    customer_address = forms.CharField(
        label="Delivery address",
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "House no., street, area, city, PIN code"}),
    )
    payment_type = forms.ChoiceField(
        label="How will you pay?",
        choices=OnlineOrder.PaymentType.choices,
        widget=forms.RadioSelect,
        initial=OnlineOrder.PaymentType.COD,
    )
    customer_note = forms.CharField(
        label="Anything else to tell us? (optional)",
        max_length=255,
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    def clean_customer_phone(self):
        phone = self.cleaned_data["customer_phone"].strip()
        digits = phone.replace(" ", "").replace("-", "").replace("+91", "")
        if not digits.isdigit() or len(digits) < 10:
            raise forms.ValidationError("Enter a valid 10-digit mobile number.")
        return phone


class OrderStatusForm(forms.ModelForm):
    class Meta:
        model = OnlineOrder
        fields = ["status", "staff_note"]
        labels = {"status": "Update status to", "staff_note": "Internal note (optional)"}
        widgets = {"staff_note": forms.Textarea(attrs={"rows": 2})}
