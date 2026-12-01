from functools import wraps

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.ledger.services import LedgerError

from . import forms, services
from .metrics import owner_summary
from .models import CapitalTransaction, Investment, Loan, LoanTransaction, OpeningBalance


def owner_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_owner:
            raise PermissionDenied("Only the owner can see this page.")
        return view(request, *args, **kwargs)

    return wrapped


def _save(request, form, service, success, redirect_to, **extra):
    """Validate, post through the service, and turn accounting errors into form errors."""
    if request.method == "POST" and form.is_valid():
        record = form.save(commit=False)
        for k, v in extra.items():
            setattr(record, k, v)
        try:
            with transaction.atomic():
                service(record, user=request.user)
        except LedgerError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, success)
            return redirect(redirect_to)
    return None


@owner_required
def overview(request):
    today = timezone.localdate()
    return render(
        request,
        "capital/overview.html",
        {
            "s": owner_summary(today),
            "capital": CapitalTransaction.objects.select_related("payment_method")[:15],
            "investments": Investment.objects.all()[:10],
            "loans": Loan.objects.all(),
            "opening": OpeningBalance.objects.filter(status=OpeningBalance.Status.POSTED).first(),
        },
    )


@owner_required
def money_in(request):
    form = forms.MoneyInForm(request.POST or None)
    done = _save(request, form, services.record_capital, "Saved. This counts as money you invested, not as shop income.", "capital:overview")
    return done or render(request, "capital/form.html", {
        "form": form,
        "title": "Money you put into the shop",
        "intro": "Use this when you bring your own money into the shop. It increases your investment. It is not sales or profit.",
    })


@owner_required
def money_out(request):
    form = forms.MoneyOutForm(request.POST or None)
    done = _save(request, form, services.record_capital, "Saved. This counts as money you took back, not as a shop expense.", "capital:overview", type=CapitalTransaction.Type.DRAWING)
    return done or render(request, "capital/form.html", {
        "form": form,
        "title": "Money you took out for personal use",
        "intro": "Use this when you take money from the shop for home or personal use. It does not reduce the shop's profit; it is money the shop returns to you.",
    })


@owner_required
def loan_new(request):
    form = forms.LoanForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        loan = form.save(commit=False)
        loan.created_by = loan.updated_by = request.user
        loan.save()
        messages.success(request, "Loan added. Now record the money you received.")
        return redirect("capital:loan_detail", pk=loan.pk)
    return render(request, "capital/form.html", {
        "form": form,
        "title": "Add a loan",
        "intro": "A loan is money you must pay back. It is never counted as income or profit.",
    })


@owner_required
def loan_detail(request, pk):
    loan = get_object_or_404(Loan, pk=pk)
    kind = request.POST.get("kind") if request.method == "POST" else None
    received_form = forms.LoanReceivedForm(request.POST if kind == "received" else None, prefix="r")
    payment_form = forms.LoanPaymentForm(request.POST if kind == "payment" else None, prefix="p")
    if kind in ("received", "payment"):
        form = received_form if kind == "received" else payment_form
        txn_type = LoanTransaction.Type.DISBURSEMENT if kind == "received" else LoanTransaction.Type.REPAYMENT
        done = _save(request, form, services.record_loan_transaction, "Saved.", request.path, loan=loan, type=txn_type)
        if done:
            return done
    return render(request, "capital/loan_detail.html", {
        "loan": loan,
        "outstanding": services.loan_outstanding(loan),
        "transactions": loan.transactions.select_related("payment_method"),
        "received_form": received_form,
        "payment_form": payment_form,
    })


@owner_required
def investment_new(request):
    form = forms.InvestmentForm(request.POST or None)
    done = _save(request, form, services.record_investment, "Investment saved.", "capital:overview")
    return done or render(request, "capital/form.html", {
        "form": form,
        "title": "Add an investment",
        "intro": "Things the shop uses for years: tools, furniture, renovation, a new counter, or the first stock. You can add old ones from 2017 with their real dates.",
    })


@owner_required
def opening_balances(request):
    existing = OpeningBalance.objects.filter(status=OpeningBalance.Status.POSTED).first()
    form = forms.OpeningBalanceForm(request.POST or None)
    if not existing:
        done = _save(request, form, services.record_opening_balances, "Starting balances saved. Daily work can start from this date.", "capital:overview")
        if done:
            return done
    return render(request, "capital/opening.html", {"form": form, "existing": existing})


CANCELLABLE = {"capital": CapitalTransaction, "loan": LoanTransaction, "investment": Investment, "opening": OpeningBalance}


@owner_required
@require_POST
def cancel(request, kind, pk):
    model = CANCELLABLE.get(kind)
    if model is None:
        raise PermissionDenied
    record = get_object_or_404(model, pk=pk)
    form = forms.CancelForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Please give a reason for cancelling.")
    else:
        try:
            with transaction.atomic():
                services.cancel(record, reason=form.cleaned_data["reason"], user=request.user)
            messages.success(request, "Cancelled. The original stays in the history with a note.")
        except LedgerError as exc:
            messages.error(request, str(exc))
    return redirect(request.POST.get("back") or "capital:overview")
