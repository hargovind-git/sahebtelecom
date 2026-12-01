from django import forms
from django.utils import timezone

from .models import CapitalTransaction, Investment, Loan, LoanTransaction, OpeningBalance, PaymentMethod


class DateInput(forms.DateInput):
    input_type = "date"


def _methods():
    return PaymentMethod.objects.filter(is_active=True)


class _Base(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if isinstance(field, forms.DateField):
                field.widget = DateInput()
                field.initial = field.initial or timezone.localdate()
            if name == "payment_method":
                field.queryset = _methods()
                field.empty_label = None if field.required else "---"


class MoneyInForm(_Base):
    type = forms.ChoiceField(
        label="What is this?",
        choices=[(CapitalTransaction.Type.INITIAL, "Money I put in to start the shop"), (CapitalTransaction.Type.ADDITIONAL, "More money I put in later")],
        widget=forms.RadioSelect,
        initial=CapitalTransaction.Type.ADDITIONAL,
    )

    class Meta:
        model = CapitalTransaction
        fields = ["type", "txn_date", "amount", "payment_method", "note"]
        labels = {"txn_date": "Date", "amount": "Amount (₹)", "payment_method": "Where did the money go?", "note": "Note (optional)"}
        help_texts = {"payment_method": "Cash drawer, bank account or UPI"}


class MoneyOutForm(_Base):
    class Meta:
        model = CapitalTransaction
        fields = ["txn_date", "amount", "payment_method", "note"]
        labels = {"txn_date": "Date", "amount": "Amount (₹)", "payment_method": "Taken from", "note": "Note (optional)"}
        help_texts = {"amount": "Money you took from the shop for home or personal use. This is not a shop expense."}


class LoanForm(_Base):
    class Meta:
        model = Loan
        fields = ["lender", "principal", "interest_rate", "start_date", "tenure_months", "emi_amount", "notes"]
        labels = {
            "lender": "Who gave the loan?",
            "principal": "Loan amount (₹)",
            "interest_rate": "Interest rate (% per year)",
            "start_date": "Loan start date",
            "tenure_months": "Number of months to repay (optional)",
            "emi_amount": "Monthly EMI (₹, optional)",
            "notes": "Note (optional)",
        }
        help_texts = {"lender": "For example: SBI, Bajaj Finance, or a relative's name"}


class LoanReceivedForm(_Base):
    class Meta:
        model = LoanTransaction
        fields = ["txn_date", "principal_part", "payment_method", "note"]
        labels = {"txn_date": "Date received", "principal_part": "Amount received (₹)", "payment_method": "Received into", "note": "Note (optional)"}


class LoanPaymentForm(_Base):
    class Meta:
        model = LoanTransaction
        fields = ["txn_date", "principal_part", "interest_part", "payment_method", "note"]
        labels = {
            "txn_date": "Date paid",
            "principal_part": "Part that reduces the loan (₹)",
            "interest_part": "Interest part (₹)",
            "payment_method": "Paid from",
            "note": "Note (optional)",
        }
        help_texts = {
            "principal_part": "Your loan statement shows this as 'principal'. It reduces what you owe; it is not a cost.",
            "interest_part": "Only interest is a real cost of the business and reduces profit.",
        }


class InvestmentForm(_Base):
    class Meta:
        model = Investment
        fields = ["name", "category", "invest_date", "amount", "funded_by", "payment_method", "useful_life_months", "business_line_tag", "note"]
        labels = {
            "name": "What did you buy or set up?",
            "category": "Type",
            "invest_date": "Date",
            "amount": "Amount (₹)",
            "funded_by": "Who paid?",
            "payment_method": "Paid from (if the shop paid)",
            "useful_life_months": "Useful for how many months?",
            "business_line_tag": "Link to a business line (optional)",
            "note": "Note (optional)",
        }
        help_texts = {"name": "For example: soldering station, glass counter, shop renovation 2017"}
        widgets = {"funded_by": forms.RadioSelect}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["payment_method"].required = False

    def clean(self):
        data = super().clean()
        if data.get("funded_by") == Investment.FundedBy.BUSINESS and not data.get("payment_method"):
            self.add_error("payment_method", "Choose how the shop paid.")
        return data


class OpeningBalanceForm(_Base):
    class Meta:
        model = OpeningBalance
        fields = ["as_of", "cash", "bank", "upi_wallet", "stock_value", "customer_dues", "supplier_dues", "customer_advances"]
        labels = {
            "as_of": "Start date",
            "cash": "Cash in the drawer (₹)",
            "bank": "Shop bank balance (₹)",
            "upi_wallet": "UPI / wallet balance (₹)",
            "stock_value": "Value of stock on the shelf (₹)",
            "customer_dues": "Customers owe you (₹)",
            "supplier_dues": "You owe suppliers (₹)",
            "customer_advances": "Repair advances you are holding (₹)",
        }


class CancelForm(forms.Form):
    reason = forms.CharField(label="Why are you cancelling this?", max_length=200)
