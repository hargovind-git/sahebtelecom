from datetime import date
from decimal import Decimal as D

import pytest

from apps.capital.models import PaymentMethod
from apps.expenses import services
from apps.expenses.models import Expense
from apps.ledger.services import LedgerError, balance, income_statement

from .factories import fund, pm

pytestmark = pytest.mark.django_db
DAY = date(2026, 3, 1)


def _expense(category="6010", amount="15000", method="Cash", note="March rent", on=DAY):
    fund("100000", method="Cash")
    exp = Expense(
        expense_date=on,
        category=category,
        amount=D(amount),
        payment_method=pm(method),
        note=note,
    )
    return services.record_expense(exp)


def test_expense_reduces_cash(flush_constraints):
    exp = _expense(category="6010", amount="15000", method="Cash")
    flush_constraints()
    assert balance("1010") == D("100000") - D("15000")


def test_expense_hits_correct_account(flush_constraints):
    _expense(category="6020", amount="3000", method="Cash", note="March electricity")
    flush_constraints()
    assert balance("6020") == D("3000")


def test_expense_reduces_net_profit(flush_constraints):
    _expense(category="6040", amount="20000", method="Bank transfer", on=DAY)
    fund("1", method="Bank transfer")  # extra fund to cover expense
    flush_constraints()
    pl = income_statement(start=DAY, end=DAY)
    assert pl["operating_expenses"] == D("20000.00")
    assert pl["net_profit"] == D("-20000.00")


def test_expense_number_assigned():
    exp = _expense()
    assert exp.number.startswith("EXP/")


def test_future_date_refused():
    fund("1000", method="Cash")
    with pytest.raises(LedgerError, match="future"):
        services.record_expense(Expense(
            expense_date=date(2099, 1, 1),
            category="6010",
            amount=D("1000"),
            payment_method=pm("Cash"),
        ))


def test_cancel_reverses_cash_and_account(flush_constraints):
    exp = _expense(category="6020", amount="5000", method="Cash")
    flush_constraints()
    assert balance("6020") == D("5000")
    services.cancel_expense(exp, reason="Entered by mistake")
    flush_constraints()
    assert balance("6020") == D("0")
    assert balance("1010") == D("100000")


def test_cancel_already_cancelled():
    exp = _expense()
    services.cancel_expense(exp, reason="wrong")
    with pytest.raises(LedgerError, match="Already cancelled"):
        services.cancel_expense(exp, reason="again")


def test_multiple_categories_sum_in_opex(flush_constraints):
    fund("200000", method="Cash")
    for category, amount in [("6010", "15000"), ("6020", "3000"), ("6040", "20000")]:
        services.record_expense(Expense(
            expense_date=DAY,
            category=category,
            amount=D(amount),
            payment_method=pm("Cash"),
        ))
    flush_constraints()
    pl = income_statement(start=DAY, end=DAY)
    assert pl["operating_expenses"] == D("38000.00")
