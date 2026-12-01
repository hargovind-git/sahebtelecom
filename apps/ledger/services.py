"""The only way money enters the books.

Other modules (sales, purchases, expenses, capital...) call `post_entry()`; they never
create JournalEntry or JournalLine rows themselves.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum

from apps.core import audit
from apps.core.models import NumberSeries

from .models import ZERO, Account, JournalEntry, JournalLine, PeriodLock

PAISE = Decimal("0.01")


class LedgerError(ValueError):
    """A posting broke an accounting rule. Nothing was saved."""


@dataclass
class Line:
    account: str | Account  # account code or instance
    debit: Decimal | int | str = ZERO
    credit: Decimal | int | str = ZERO
    party_type: str = ""
    party_id: str = ""
    memo: str = ""


def _money(value) -> Decimal:
    if isinstance(value, float):
        raise LedgerError("Use Decimal or string for money, never float.")
    amount = Decimal(str(value))
    if amount != amount.quantize(PAISE):
        raise LedgerError(f"Amount {amount} has more than 2 decimal places.")
    return amount.quantize(PAISE)


def _resolve(account) -> Account:
    if isinstance(account, Account):
        return account
    try:
        return Account.objects.get(code=account)
    except Account.DoesNotExist as exc:
        raise LedgerError(f"Unknown account code {account}.") from exc


def check_period_open(entry_date: date):
    lock = PeriodLock.load().locked_until
    if lock and entry_date <= lock:
        raise LedgerError(f"Books are locked up to {lock:%d %b %Y}. Choose a later date.")


@transaction.atomic
def post_entry(*, entry_date: date, narration: str, lines: list[Line], source_type: str = "", source_id: str = "", user=None, reversal_of: JournalEntry | None = None) -> JournalEntry:
    if not narration.strip():
        raise LedgerError("Narration is required.")
    if len(lines) < 2:
        raise LedgerError("An entry needs at least two lines.")
    check_period_open(entry_date)

    prepared = []
    total_dr = total_cr = ZERO
    for ln in lines:
        dr, cr = _money(ln.debit), _money(ln.credit)
        if dr < 0 or cr < 0:
            raise LedgerError("Debit and credit cannot be negative.")
        if (dr > 0) == (cr > 0):
            raise LedgerError("Each line must have either a debit or a credit.")
        account = _resolve(ln.account)
        if not account.is_active:
            raise LedgerError(f"Account {account} is inactive.")
        prepared.append((account, dr, cr, ln))
        total_dr += dr
        total_cr += cr
    if total_dr != total_cr:
        raise LedgerError(f"Entry does not balance: debit {total_dr} vs credit {total_cr}.")

    entry = JournalEntry.objects.create(
        number=NumberSeries.next("journal", entry_date),
        entry_date=entry_date,
        narration=narration.strip(),
        source_type=source_type,
        source_id=str(source_id or ""),
        posted_by=user if (user and user.pk) else None,
        reversal_of=reversal_of,
    )
    JournalLine.objects.bulk_create(
        JournalLine(entry=entry, account=a, debit=dr, credit=cr, party_type=ln.party_type, party_id=str(ln.party_id or ""), memo=ln.memo)
        for a, dr, cr, ln in prepared
    )
    audit.record(
        "post",
        instance=entry,
        user=user,
        summary=f"{entry.number} {entry.narration}",
        after={"date": entry_date.isoformat(), "total": str(total_dr), "lines": [[a.code, str(dr), str(cr)] for a, dr, cr, _ in prepared]},
    )
    return entry


@transaction.atomic
def reverse_entry(entry: JournalEntry, *, reason: str, entry_date: date | None = None, user=None) -> JournalEntry:
    """Cancel a posted entry by posting its mirror image. The original stays visible."""
    entry = JournalEntry.objects.select_for_update().get(pk=entry.pk)
    if entry.status != JournalEntry.Status.POSTED:
        raise LedgerError(f"{entry.number} is already reversed.")
    if entry.reversal_of_id:
        raise LedgerError("A reversal cannot itself be reversed; post a new correct entry instead.")
    if not reason.strip():
        raise LedgerError("A reason is required to reverse an entry.")
    mirror = [
        Line(account=l.account, debit=l.credit, credit=l.debit, party_type=l.party_type, party_id=l.party_id, memo=l.memo)
        for l in entry.lines.select_related("account")
    ]
    reversal = post_entry(
        entry_date=entry_date or entry.entry_date,
        narration=f"Reversal of {entry.number}: {reason.strip()}"[:255],
        lines=mirror,
        source_type=entry.source_type,
        source_id=entry.source_id,
        user=user,
        reversal_of=entry,
    )
    JournalEntry.objects.filter(pk=entry.pk).update(status=JournalEntry.Status.REVERSED)
    audit.record("reverse", instance=entry, user=user, summary=f"{entry.number} reversed by {reversal.number}: {reason}")
    return reversal


# ---- Balances -----------------------------------------------------------------


def _lines(start: date | None = None, end: date | None = None):
    qs = JournalLine.objects.all()
    if start:
        qs = qs.filter(entry__entry_date__gte=start)
    if end:
        qs = qs.filter(entry__entry_date__lte=end)
    return qs


def balance(account, *, start: date | None = None, end: date | None = None) -> Decimal:
    """Balance in the account's natural direction (positive = normal)."""
    account = _resolve(account)
    totals = _lines(start, end).filter(account=account).aggregate(dr=Sum("debit"), cr=Sum("credit"))
    dr, cr = totals["dr"] or ZERO, totals["cr"] or ZERO
    return dr - cr if account.is_debit_normal else cr - dr


def total_by(*, start=None, end=None, **account_filter) -> Decimal:
    """Sum of natural balances for every account matching the filter."""
    return sum((balance(a, start=start, end=end) for a in Account.objects.filter(**account_filter)), ZERO)


def trial_balance(*, end: date | None = None):
    rows = []
    for account in Account.objects.all():
        totals = _lines(None, end).filter(account=account).aggregate(dr=Sum("debit"), cr=Sum("credit"))
        dr, cr = totals["dr"] or ZERO, totals["cr"] or ZERO
        if dr or cr:
            net = dr - cr
            rows.append({"account": account, "debit": max(net, ZERO), "credit": max(-net, ZERO)})
    return rows


def income_statement(*, start: date, end: date) -> dict:
    """Profit & loss. Capital, loans and drawings never appear here by construction:
    only income and expense accounts are read."""
    T, S = Account.Type, Account.Subtype
    revenue = total_by(start=start, end=end, type=T.INCOME, subtype=S.OPERATING_INCOME)
    other_income = total_by(start=start, end=end, type=T.INCOME, subtype=S.OTHER_INCOME)
    cogs = total_by(start=start, end=end, type=T.EXPENSE, subtype=S.COGS)
    opex = total_by(start=start, end=end, type=T.EXPENSE, subtype=S.OPERATING_EXPENSE)
    depreciation = total_by(start=start, end=end, type=T.EXPENSE, subtype=S.DEPRECIATION)
    interest = total_by(start=start, end=end, type=T.EXPENSE, subtype=S.INTEREST)
    gross_profit = revenue - cogs
    net_profit = gross_profit - opex - depreciation - interest + other_income
    return {
        "revenue": revenue,
        "cogs": cogs,
        "gross_profit": gross_profit,
        "gross_margin_pct": (gross_profit / revenue * 100).quantize(Decimal("0.1")) if revenue else ZERO,
        "operating_expenses": opex,
        "depreciation": depreciation,
        "interest": interest,
        "other_income": other_income,
        "net_profit": net_profit,
    }


def balance_sheet(*, end: date) -> dict:
    T, S = Account.Type, Account.Subtype
    assets = total_by(end=end, type=T.ASSET)
    contra = total_by(end=end, subtype=S.CONTRA_ASSET)  # natural (debit) balance is negative
    liabilities = total_by(end=end, type=T.LIABILITY)
    capital = total_by(end=end, subtype=S.CAPITAL) + total_by(end=end, subtype=S.RETAINED)
    drawings = total_by(end=end, subtype=S.DRAWINGS)
    income = total_by(end=end, type=T.INCOME)
    expenses = total_by(end=end, type=T.EXPENSE)
    profit_to_date = income - expenses
    equity = capital - drawings + profit_to_date
    return {
        "assets": assets,
        "of_which_accumulated_depreciation": contra,
        "liabilities": liabilities,
        "owner_capital": capital,
        "drawings": drawings,
        "profit_to_date": profit_to_date,
        "equity": equity,
        "balanced": assets == liabilities + equity,
    }


def cash_and_bank(*, end: date | None = None) -> dict:
    S = Account.Subtype
    cash = total_by(end=end, subtype=S.CASH)
    bank = total_by(end=end, subtype=S.BANK)
    return {"cash": cash, "bank": bank, "total": cash + bank}
