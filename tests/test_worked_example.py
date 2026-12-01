"""The worked example from the plan document, posted through the ledger.
Every module that is built later must keep these numbers true."""

from datetime import date
from decimal import Decimal

import pytest

from apps.ledger.services import Line, balance, balance_sheet, cash_and_bank, income_statement, post_entry

pytestmark = pytest.mark.django_db
START, END = date(2026, 12, 1), date(2026, 12, 31)


def post(day, narration, *lines):
    post_entry(entry_date=date(2026, 12, day), narration=narration, lines=list(lines))


def test_one_month_matches_the_plan(flush_constraints):
    post(1, "Owner capital", Line("1020", debit="200000"), Line("3010", credit="200000"))
    post(1, "Business loan received", Line("1020", debit="100000"), Line("2200", credit="100000"))
    post(2, "Repair equipment", Line("1500", debit="60000"), Line("1020", credit="60000"))
    post(3, "Stock bought on credit", Line("1200", debit="150000"), Line("2010", credit="150000"))
    post(10, "Supplier paid", Line("2010", debit="100000"), Line("1020", credit="100000"))
    # Sales of 1,20,000 (cost 70,000) and repairs of 50,000 (labour 30,000, parts 20,000; parts cost 8,000)
    post(
        31, "Sales and repairs for the month",
        Line("1010", debit="60000"), Line("1020", debit="100000"), Line("1100", debit="10000"),
        Line("4010", credit="120000"), Line("4020", credit="30000"), Line("4030", credit="20000"),
    )
    post(31, "Cost of goods sold", Line("5010", debit="70000"), Line("5020", debit="8000"), Line("1200", credit="78000"))
    post(
        31, "Monthly expenses",
        Line("6010", debit="15000"), Line("6040", debit="20000"), Line("6020", debit="3000"),
        Line("1010", credit="18000"), Line("1020", credit="20000"),
    )
    post(31, "Loan EMI", Line("2200", debit="9000"), Line("6600", debit="1000"), Line("1020", credit="10000"))
    post(31, "Owner withdrawal", Line("3020", debit="15000"), Line("1010", credit="15000"))
    post(31, "Depreciation (60,000 over 60 months)", Line("6500", debit="1000"), Line("1590", credit="1000"))
    flush_constraints()

    pl = income_statement(start=START, end=END)
    assert pl["revenue"] == Decimal("170000.00")  # capital and loan are not revenue
    assert pl["cogs"] == Decimal("78000.00")
    assert pl["gross_profit"] == Decimal("92000.00")
    assert pl["gross_margin_pct"] == Decimal("54.1")
    assert pl["operating_expenses"] == Decimal("38000.00")
    assert pl["depreciation"] == Decimal("1000.00")
    assert pl["interest"] == Decimal("1000.00")  # EMI principal is not an expense
    assert pl["net_profit"] == Decimal("52000.00")

    money = cash_and_bank(end=END)
    assert money == {"cash": Decimal("27000.00"), "bank": Decimal("210000.00"), "total": Decimal("237000.00")}
    assert balance("1200") == Decimal("72000.00")
    assert balance("1100") == Decimal("10000.00")
    assert balance("2010") == Decimal("50000.00")
    assert balance("2200") == Decimal("91000.00")

    bs = balance_sheet(end=END)
    assert bs["assets"] == Decimal("378000.00")
    assert bs["liabilities"] == Decimal("141000.00")
    assert bs["equity"] == Decimal("237000.00")
    assert bs["balanced"] is True

    roi = pl["net_profit"] / balance("3010") * 100
    recovery = bs["drawings"] / balance("3010") * 100
    assert roi == Decimal("26")
    assert recovery == Decimal("7.5")
