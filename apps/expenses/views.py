from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.permissions import owner_required
from apps.ledger.services import LedgerError

from . import services
from .forms import CancelForm, ExpenseForm
from .models import Expense


@owner_required
def expense_list(request):
    today = timezone.localdate()
    month_start = today.replace(day=1)
    try:
        from datetime import date
        start = date.fromisoformat(request.GET.get("from", month_start.isoformat()))
        end = date.fromisoformat(request.GET.get("to", today.isoformat()))
    except ValueError:
        start, end = month_start, today

    expenses = Expense.objects.filter(expense_date__gte=start, expense_date__lte=end).select_related("payment_method")
    total = services.monthly_total(start, end)
    return render(request, "expenses/list.html", {
        "expenses": expenses,
        "total": total,
        "start": start,
        "end": end,
        "today": today,
    })


@owner_required
def expense_new(request):
    form = ExpenseForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        expense = form.save(commit=False)
        try:
            with transaction.atomic():
                services.record_expense(expense, user=request.user)
        except LedgerError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, f"Saved. {expense.get_category_display()} ₹{expense.amount:,.2f} on {expense.expense_date:%d %b %Y}.")
            return redirect("expenses:list")
    return render(request, "expenses/form.html", {"form": form})


@owner_required
@require_POST
def expense_cancel(request, pk):
    expense = get_object_or_404(Expense, pk=pk)
    form = CancelForm(request.POST)
    if form.is_valid():
        try:
            with transaction.atomic():
                services.cancel_expense(expense, reason=form.cleaned_data["reason"], user=request.user)
            messages.success(request, "Cancelled. The original stays in the history.")
        except LedgerError as exc:
            messages.error(request, str(exc))
    else:
        messages.error(request, "Please give a reason for cancelling.")
    return redirect("expenses:list")
