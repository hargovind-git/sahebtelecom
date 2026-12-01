from django import forms
from django.utils import timezone

from apps.capital.forms import DateInput
from apps.capital.models import PaymentMethod

from .models import Expense


def _methods():
    return PaymentMethod.objects.filter(is_active=True)


class ExpenseForm(forms.ModelForm):
    class Meta:
        model = Expense
        fields = ["expense_date", "category", "amount", "payment_method", "note"]
        labels = {
            "expense_date": "Date",
            "category": "What is this expense for?",
            "amount": "Amount (₹)",
            "payment_method": "Paid from",
            "note": "Description or reference (optional)",
        }
        help_texts = {
            "category": "Choose the closest match. All these costs reduce your profit.",
        }
        widgets = {
            "expense_date": DateInput(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["expense_date"].initial = timezone.localdate()
        self.fields["payment_method"].queryset = _methods()
        self.fields["payment_method"].empty_label = None


class CancelForm(forms.Form):
    reason = forms.CharField(
        label="Why are you cancelling this?",
        max_length=200,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
