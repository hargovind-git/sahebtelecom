"""Posting rules for capital, loans, investments and opening balances.

| Event                       | Debit                                 | Credit                 |
|-----------------------------|---------------------------------------|------------------------|
| Capital in                  | Cash/Bank (method)                    | 3010 Owner capital     |
| Owner withdrawal            | 3020 Owner drawings                   | Cash/Bank (method)     |
| Loan received               | Cash/Bank (method)                    | 2200 Loans payable     |
| Loan repayment / EMI        | 2200 (principal) + 6600 (interest)    | Cash/Bank (method)     |
| Investment paid by shop     | Asset account for the category        | Cash/Bank (method)     |
| Investment paid by owner    | Asset account for the category        | 3010 Owner capital     |
| Opening balances            | differences to actual balances        | 3030 Retained earnings |
"""

from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.core.models import BusinessSettings
from apps.core.templatetags.humanize_inr import format_inr
from apps.ledger.models import ZERO, Account
from apps.ledger.services import LedgerError, Line, balance, post_entry, reverse_entry

from .models import CapitalTransaction, Investment, Loan, LoanTransaction, OpeningBalance

CAPITAL, DRAWINGS, RETAINED = "3010", "3020", "3030"
LOANS, INTEREST = "2200", "6600"


def _check_not_future(d):
    if d > timezone.localdate():
        raise LedgerError("Date cannot be in the future.")


def _stamp(record, user):
    if user and user.pk:
        record.created_by = record.created_by or user
        record.updated_by = user


@transaction.atomic
def record_capital(txn: CapitalTransaction, user=None) -> CapitalTransaction:
    _check_not_future(txn.txn_date)
    method_account = txn.payment_method.account
    if txn.type == CapitalTransaction.Type.DRAWING:
        available = balance(method_account, end=txn.txn_date)
        if txn.amount > available:
            raise LedgerError(f"Only {format_inr(available)} is in {method_account.name} on that date, so you cannot take out {format_inr(txn.amount)}.")
        lines = [Line(DRAWINGS, debit=txn.amount), Line(method_account, credit=txn.amount)]
    else:
        lines = [Line(method_account, debit=txn.amount), Line(CAPITAL, credit=txn.amount)]
    _stamp(txn, user)
    txn.save()
    narration = f"{txn.get_type_display()}" + (f": {txn.note}" if txn.note else "")
    txn.journal_entry = post_entry(
        entry_date=txn.txn_date, narration=narration[:255], lines=lines, source_type="capital", source_id=txn.pk, user=user
    )
    txn.save(update_fields=["journal_entry"])
    return txn


def loan_outstanding(loan: Loan, end=None) -> Decimal:
    """Principal still owed on this loan (from the ledger)."""
    qs = loan.transactions.filter(status=LoanTransaction.Status.POSTED)
    if end:
        qs = qs.filter(txn_date__lte=end)
    total = ZERO
    for t in qs:
        total += t.principal_part if t.type == LoanTransaction.Type.DISBURSEMENT else -t.principal_part
    return total


@transaction.atomic
def record_loan_transaction(txn: LoanTransaction, user=None) -> LoanTransaction:
    _check_not_future(txn.txn_date)
    loan = Loan.objects.select_for_update().get(pk=txn.loan_id)
    method_account = txn.payment_method.account
    party = {"party_type": "lender", "party_id": str(loan.pk)}
    if txn.type == LoanTransaction.Type.DISBURSEMENT:
        if txn.interest_part:
            raise LedgerError("A loan receipt has no interest part.")
        if txn.principal_part <= 0:
            raise LedgerError("Enter the amount received.")
        if loan_outstanding(loan) + txn.principal_part > loan.principal:
            raise LedgerError(f"This is more than the loan amount of {format_inr(loan.principal)}.")
        lines = [Line(method_account, debit=txn.principal_part), Line(LOANS, credit=txn.principal_part, **party)]
    else:
        if txn.principal_part + txn.interest_part <= 0:
            raise LedgerError("Enter the principal and/or interest paid.")
        owed = loan_outstanding(loan, end=txn.txn_date)
        if txn.principal_part > owed:
            raise LedgerError(f"Only {format_inr(owed)} of the loan is left to repay on that date.")
        lines = []
        if txn.principal_part:
            lines.append(Line(LOANS, debit=txn.principal_part, **party))
        if txn.interest_part:
            lines.append(Line(INTEREST, debit=txn.interest_part, **party))
        lines.append(Line(method_account, credit=txn.principal_part + txn.interest_part))
    _stamp(txn, user)
    txn.save()
    txn.journal_entry = post_entry(
        entry_date=txn.txn_date,
        narration=f"{txn.get_type_display()}: {loan.lender}",
        lines=lines,
        source_type="loan",
        source_id=txn.pk,
        user=user,
    )
    txn.save(update_fields=["journal_entry"])
    if txn.type == LoanTransaction.Type.REPAYMENT and loan_outstanding(loan) == 0:
        loan.status = Loan.Status.CLOSED
        loan.save(update_fields=["status"])
    return txn


@transaction.atomic
def record_investment(inv: Investment, user=None) -> Investment:
    _check_not_future(inv.invest_date)
    asset = Investment.ASSET_ACCOUNT[inv.category]
    if inv.funded_by == Investment.FundedBy.BUSINESS:
        if not inv.payment_method:
            raise LedgerError("Choose how the shop paid.")
        credit = inv.payment_method.account
    else:
        inv.payment_method = None
        credit = CAPITAL  # owner's own money: counts as capital invested
    _stamp(inv, user)
    inv.save()
    inv.journal_entry = post_entry(
        entry_date=inv.invest_date,
        narration=f"Investment: {inv.name}",
        lines=[Line(asset, debit=inv.amount, memo=inv.get_category_display()), Line(credit, credit=inv.amount)],
        source_type="investment",
        source_id=inv.pk,
        user=user,
    )
    inv.save(update_fields=["journal_entry"])
    return inv


# Opening balance fields -> ledger account. Debit-normal accounts first.
OPENING_ACCOUNTS = [
    ("cash", "1010"),
    ("bank", "1020"),
    ("upi_wallet", "1030"),
    ("stock_value", "1200"),
    ("customer_dues", "1100"),
    ("supplier_dues", "2010"),
    ("customer_advances", "2100"),
]


@transaction.atomic
def record_opening_balances(ob: OpeningBalance, user=None) -> OpeningBalance:
    """Bring the books to the real balances on the go-live date.

    Capital, drawings, loans and investments since 2017 are entered first on their real
    dates. This then posts only the differences, dated the day before go-live, and the
    balancing figure is the profit the shop kept before the ERP existed.
    """
    _check_not_future(ob.as_of)
    if OpeningBalance.objects.filter(status=OpeningBalance.Status.POSTED).exclude(pk=ob.pk).exists():
        raise LedgerError("Opening balances are already posted. Cancel them first to enter them again.")
    day_before = ob.as_of - timedelta(days=1)
    lines, offset = [], ZERO
    for field, code in OPENING_ACCOUNTS:
        actual = getattr(ob, field)
        if actual < 0:
            raise LedgerError("Opening balances cannot be negative.")
        account = Account.objects.get(code=code)
        diff = actual - balance(account, end=day_before)
        if not diff:
            continue
        debit_side = (diff > 0) == account.is_debit_normal
        amount = abs(diff)
        lines.append(Line(account, debit=amount) if debit_side else Line(account, credit=amount))
        offset += amount if debit_side else -amount
    if offset > 0:
        lines.append(Line(RETAINED, credit=offset, memo="Profit kept in the business before go-live"))
    elif offset < 0:
        lines.append(Line(RETAINED, debit=-offset, memo="Loss carried in before go-live"))
    if not lines:
        raise LedgerError("The books already match these balances; nothing to post.")
    ob.retained_earnings = offset
    _stamp(ob, user)
    ob.save()
    ob.journal_entry = post_entry(
        entry_date=day_before,
        narration=f"Opening balances as of {ob.as_of:%d %b %Y}",
        lines=lines,
        source_type="opening",
        source_id=ob.pk,
        user=user,
    )
    ob.save(update_fields=["journal_entry", "retained_earnings"])
    settings_row = BusinessSettings.load()
    settings_row.go_live_date = ob.as_of
    settings_row.save()
    return ob


@transaction.atomic
def cancel(record, *, reason: str, user=None):
    """Cancel any posted record by reversing its journal entry. Nothing is deleted."""
    record = type(record).objects.select_for_update().get(pk=record.pk)
    if record.is_cancelled:
        raise LedgerError("Already cancelled.")
    if not reason.strip():
        raise LedgerError("Give a reason for cancelling.")
    reverse_entry(record.journal_entry, reason=reason, user=user)
    record.status = record.Status.CANCELLED
    record.cancel_reason = reason.strip()[:255]
    record.updated_by = user if (user and user.pk) else None
    record.save(update_fields=["status", "cancel_reason", "updated_by", "updated_at"])
    if isinstance(record, LoanTransaction):
        loan = record.loan
        loan.status = Loan.Status.ACTIVE if loan_outstanding(loan) > 0 else Loan.Status.CLOSED
        loan.save(update_fields=["status"])
    return record
