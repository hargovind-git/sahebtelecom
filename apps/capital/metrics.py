"""Owner-level numbers in plain language: how much you put in, took out, earned, and
whether the shop has paid you back."""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from apps.core.models import BusinessSettings
from apps.core.templatetags.humanize_inr import format_inr
from apps.ledger.models import ZERO, JournalLine
from apps.ledger.services import balance, cash_and_bank, income_statement

ONE_DP = Decimal("0.1")


def _month_start(d: date, back: int = 0) -> date:
    y, m = d.year, d.month - back
    while m <= 0:
        m += 12
        y -= 1
    return date(y, m, 1)


def _pct(part: Decimal, whole: Decimal):
    if not whole:
        return None
    return (part / whole * 100).quantize(ONE_DP, ROUND_HALF_UP)


def first_capital_date():
    line = (
        JournalLine.objects.filter(account__code="3010", credit__gt=0)
        .order_by("entry__entry_date")
        .select_related("entry")
        .first()
    )
    return line.entry.entry_date if line else None


def owner_summary(as_of: date) -> dict:
    put_in = balance("3010", end=as_of)  # cash and things you paid for yourself
    taken_out = balance("3020", end=as_of)
    go_live = BusinessSettings.load().go_live_date
    # All profit: what the starting balances worked out, plus everything the books recorded.
    total_profit = balance("3030", end=as_of) + income_statement(start=date(1900, 1, 1), end=as_of)["net_profit"]
    if go_live:
        since = income_statement(start=go_live, end=as_of)["net_profit"]
    else:
        since = income_statement(start=date(1900, 1, 1), end=as_of)["net_profit"]
    profit_before = total_profit - since
    money = cash_and_bank(end=as_of)

    started = first_capital_date()
    years = Decimal((as_of - started).days) / Decimal("365.25") if started else ZERO
    roi_total = _pct(total_profit, put_in)
    roi_per_year = (roi_total / years).quantize(ONE_DP, ROUND_HALF_UP) if roi_total is not None and years >= 1 else None

    # Average monthly profit over the last 6 full months since go-live.
    this_month = _month_start(as_of)
    window_start = _month_start(as_of, 6)
    if go_live and go_live > window_start:
        window_start = _month_start(go_live) if go_live.day == 1 else _month_start(go_live, -1)
    months = max((this_month.year - window_start.year) * 12 + this_month.month - window_start.month, 0)
    avg_monthly = ZERO
    if months:
        from datetime import timedelta

        avg_monthly = (income_statement(start=window_start, end=this_month - timedelta(days=1))["net_profit"] / months).quantize(Decimal("0.01"))

    remaining = max(put_in - total_profit, ZERO)
    if put_in and remaining == 0:
        payback = "Your profits have already covered all the money you put in."
        months_to_payback = 0
    elif avg_monthly > 0 and put_in:
        months_to_payback = int((remaining / avg_monthly).to_integral_value(rounding="ROUND_CEILING"))
        payback = f"At about {format_inr(avg_monthly.quantize(Decimal('1')))} profit a month, profits will cover your investment in about {months_to_payback} months."
    elif put_in:
        months_to_payback = None
        payback = "Not enough monthly profit data yet to estimate when you will get your money back."
    else:
        months_to_payback = None
        payback = "Add the money you put into the shop to see this."

    return {
        "as_of": as_of,
        "money_put_in": put_in,
        "money_taken_out": taken_out,
        "profit_before_system": profit_before,
        "profit_since_system": since,
        "total_profit": total_profit,
        "loans_left_to_repay": balance("2200", end=as_of),
        "cash": money["cash"],
        "bank": money["bank"],
        "roi_total_pct": roi_total,
        "roi_per_year_pct": roi_per_year,
        "years_running": years.quantize(ONE_DP) if years else ZERO,
        "money_back_pct": _pct(taken_out, put_in),
        "still_to_recover": remaining,
        "avg_monthly_profit": avg_monthly,
        "months_to_payback": months_to_payback,
        "payback_text": payback,
        "go_live": go_live,
    }
