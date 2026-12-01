"""Posting rules for running expenses.

| Event            | Debit              | Credit              |
|------------------|--------------------|---------------------|
| Expense recorded | Expense account    | Cash / Bank / UPI   |
| Expense cancelled| (reversal)         | (reversal)          |
"""

from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.core.models import NumberSeries
from apps.ledger.models import ZERO
from apps.ledger.services import LedgerError, Line, post_entry, reverse_entry

from .models import Expense

PAISE = Decimal("0.01")


@transaction.atomic
def record_expense(expense: Expense, user=None) -> Expense:
    if expense.expense_date > timezone.localdate():
        raise LedgerError("Date cannot be in the future.")
    expense.number = NumberSeries.next("expense", expense.expense_date)
    if user and user.pk:
        expense.created_by = expense.updated_by = user
    expense.save()
    expense.journal_entry = post_entry(
        entry_date=expense.expense_date,
        narration=(expense.get_category_display() + (f": {expense.note}" if expense.note else ""))[:255],
        lines=[
            Line(expense.category, debit=expense.amount),
            Line(expense.payment_method.account, credit=expense.amount),
        ],
        source_type="expense",
        source_id=expense.pk,
        user=user,
    )
    expense.save(update_fields=["journal_entry"])
    return expense


@transaction.atomic
def cancel_expense(expense: Expense, *, reason: str, user=None) -> Expense:
    expense = Expense.objects.select_for_update().get(pk=expense.pk)
    if expense.is_cancelled:
        raise LedgerError("Already cancelled.")
    if not reason.strip():
        raise LedgerError("Give a reason for cancelling.")
    reverse_entry(expense.journal_entry, reason=reason, user=user)
    expense.status = Expense.Status.CANCELLED
    expense.cancel_reason = reason.strip()[:255]
    expense.updated_by = user if (user and user.pk) else None
    expense.save(update_fields=["status", "cancel_reason", "updated_by", "updated_at"])
    return expense


def monthly_total(start, end) -> Decimal:
    """Total of all active expenses between start and end (inclusive)."""
    from django.db.models import Sum
    result = (
        Expense.objects.filter(
            status=Expense.Status.POSTED,
            expense_date__gte=start,
            expense_date__lte=end,
        )
        .aggregate(total=Sum("amount"))
    )
    return result["total"] or ZERO
