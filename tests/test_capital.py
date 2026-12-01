from datetime import date
from decimal import Decimal

import pytest
from django.urls import reverse
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.capital import services
from apps.capital.metrics import owner_summary
from apps.capital.models import CapitalTransaction, Investment, Loan, LoanTransaction, OpeningBalance, PaymentMethod
from apps.core.models import BusinessSettings
from apps.core.templatetags.humanize_inr import format_inr
from apps.ledger.services import LedgerError, balance, income_statement

pytestmark = pytest.mark.django_db
D = Decimal


def pm(name):
    return PaymentMethod.objects.get(name=name)


def capital(amount, on, type_="initial", method="Bank transfer"):
    return services.record_capital(CapitalTransaction(type=type_, txn_date=on, amount=D(amount), payment_method=pm(method)))


def test_payment_methods_seeded():
    assert list(PaymentMethod.objects.values_list("name", flat=True)) == ["Cash", "UPI", "Bank transfer", "Card", "Cheque"]
    assert pm("UPI").account.code == "1030"


def test_capital_and_withdrawal_never_touch_profit(flush_constraints):
    capital("200000", date(2017, 1, 1), method="Cash")
    services.record_capital(CapitalTransaction(type="drawing", txn_date=date(2017, 2, 1), amount=D("15000"), payment_method=pm("Cash")))
    flush_constraints()
    assert balance("1010") == D("185000.00")
    assert income_statement(start=date(2000, 1, 1), end=date(2030, 1, 1))["net_profit"] == 0


def test_cannot_withdraw_more_than_is_in_the_drawer():
    capital("1000", date(2017, 1, 1), method="Cash")
    with pytest.raises(LedgerError, match="Only ₹1,000 is in Cash in hand"):
        services.record_capital(CapitalTransaction(type="drawing", txn_date=date(2017, 1, 2), amount=D("1500"), payment_method=pm("Cash")))


def test_future_dates_are_refused():
    with pytest.raises(LedgerError, match="future"):
        capital("1", date(2099, 1, 1))


def test_loan_lifecycle_only_interest_is_a_cost(flush_constraints):
    loan = Loan.objects.create(lender="SBI", principal=D("100000"), interest_rate=D("12"), start_date=date(2018, 1, 1))
    services.record_loan_transaction(LoanTransaction(loan=loan, type="disbursement", txn_date=date(2018, 1, 1), principal_part=D("100000"), payment_method=pm("Bank transfer")))
    services.record_loan_transaction(LoanTransaction(loan=loan, type="repayment", txn_date=date(2018, 2, 1), principal_part=D("9000"), interest_part=D("1000"), payment_method=pm("Bank transfer")))
    flush_constraints()
    assert services.loan_outstanding(loan) == D("91000.00")
    assert balance("2200") == D("91000.00")
    pl = income_statement(start=date(2018, 1, 1), end=date(2018, 12, 31))
    assert pl["interest"] == D("1000.00") and pl["net_profit"] == D("-1000.00")
    with pytest.raises(LedgerError, match="more than the loan amount"):
        services.record_loan_transaction(LoanTransaction(loan=loan, type="disbursement", txn_date=date(2018, 3, 1), principal_part=D("10000"), payment_method=pm("Bank transfer")))
    with pytest.raises(LedgerError, match="Only ₹91,000 of the loan is left"):
        services.record_loan_transaction(LoanTransaction(loan=loan, type="repayment", txn_date=date(2018, 3, 1), principal_part=D("95000"), payment_method=pm("Bank transfer")))
    services.record_loan_transaction(LoanTransaction(loan=loan, type="repayment", txn_date=date(2018, 3, 1), principal_part=D("91000"), payment_method=pm("Bank transfer")))
    loan.refresh_from_db()
    assert loan.status == "closed"


def test_investment_paid_by_owner_counts_as_money_put_in(flush_constraints):
    services.record_investment(Investment(name="Soldering station", category="equipment", invest_date=date(2017, 1, 5), amount=D("12000"), funded_by="owner"))
    capital("50000", date(2017, 1, 1))
    services.record_investment(Investment(name="Glass counter", category="furniture", invest_date=date(2017, 1, 6), amount=D("20000"), funded_by="business", payment_method=pm("Bank transfer")))
    flush_constraints()
    assert balance("3010") == D("62000.00")  # 50,000 cash + 12,000 equipment bought personally
    assert balance("1500") == D("12000.00") and balance("1510") == D("20000.00")
    assert balance("1020") == D("30000.00")


def test_opening_balances_work_out_profit_kept_before_go_live(flush_constraints):
    capital("200000", date(2017, 1, 1))
    services.record_capital(CapitalTransaction(type="drawing", txn_date=date(2020, 6, 1), amount=D("50000"), payment_method=pm("Bank transfer")))
    services.record_investment(Investment(name="Tools", category="equipment", invest_date=date(2017, 1, 10), amount=D("60000"), funded_by="business", payment_method=pm("Bank transfer")))
    # Books now say bank = 90,000. Real counts on go-live day:
    ob = services.record_opening_balances(OpeningBalance(
        as_of=date(2026, 12, 1), cash=D("15000"), bank=D("120000"), stock_value=D("180000"),
        customer_dues=D("5000"), supplier_dues=D("30000"),
    ))
    flush_constraints()
    # Worth today = 15,000 + 1,20,000 + 1,80,000 + 5,000 + 60,000 tools - 30,000 = 3,50,000
    # Profit kept = worth - put in + taken out = 3,50,000 - 2,00,000 + 50,000 = 2,00,000
    assert ob.retained_earnings == D("200000.00")
    assert balance("1020") == D("120000.00") and balance("1200") == D("180000.00")
    assert ob.journal_entry.entry_date == date(2026, 11, 30)
    assert BusinessSettings.load().go_live_date == date(2026, 12, 1)
    with pytest.raises(LedgerError, match="already posted"):
        services.record_opening_balances(OpeningBalance(as_of=date(2026, 12, 1), cash=D("1")))

    s = owner_summary(date(2026, 12, 1))
    assert s["money_put_in"] == D("200000.00")
    assert s["money_taken_out"] == D("50000.00")
    assert s["total_profit"] == D("200000.00")
    assert s["roi_total_pct"] == D("100.0")
    assert s["money_back_pct"] == D("25.0")
    assert s["roi_per_year_pct"] == D("10.1")  # 100% over ~9.9 years
    assert "already covered" in s["payback_text"]


def test_cancel_reverses_and_keeps_history(flush_constraints):
    t = capital("5000", date(2020, 1, 1))
    services.cancel(t, reason="Entered twice")
    flush_constraints()
    t.refresh_from_db()
    assert t.status == "cancelled" and t.cancel_reason == "Entered twice"
    assert balance("3010") == 0
    assert CapitalTransaction.objects.count() == 1
    with pytest.raises(LedgerError, match="Already cancelled"):
        services.cancel(t, reason="again")


@pytest.mark.parametrize("value, text", [("0", "₹0"), ("999.5", "₹999.50"), ("1234567", "₹12,34,567"), ("-250000", "−₹2,50,000")])
def test_indian_rupee_format(value, text):
    assert format_inr(value) == text


# ---- screens ---------------------------------------------------------------------


@pytest.fixture
def owner_client(client, owner):
    TOTPDevice.objects.create(user=owner, name="phone", confirmed=True)
    client.force_login(owner)
    session = client.session
    from django_otp import DEVICE_ID_SESSION_KEY

    session[DEVICE_ID_SESSION_KEY] = TOTPDevice.objects.get(user=owner).persistent_id
    session.save()
    return client


def test_owner_can_record_money_in_through_the_screen(owner_client):
    page = owner_client.get(reverse("capital:overview"))
    assert page.status_code == 200 and b"Money you put in" in page.content
    for word in (b"debit", b"credit", b"equity", b"ledger", b"journal"):
        assert word not in page.content.lower()
    r = owner_client.post(reverse("capital:money_in"), {"type": "initial", "txn_date": "2017-01-01", "amount": "150000", "payment_method": pm("Cash").pk})
    assert r.status_code == 302
    assert balance("3010") == D("150000.00")
    page = owner_client.get(reverse("capital:overview"))
    assert "₹1,50,000".encode() in page.content


def test_screen_shows_plain_error(owner_client):
    r = owner_client.post(reverse("capital:money_out"), {"txn_date": "2017-01-01", "amount": "500", "payment_method": pm("Cash").pk})
    assert r.status_code == 200
    assert "Only ₹0 is in Cash in hand on that date, so you cannot take out ₹500.".encode() in r.content


def test_staff_cannot_see_owner_money(client, django_user_model):
    from django.contrib.auth.models import Group
    from django.core.management import call_command

    call_command("setup_roles", verbosity=0)
    staff = django_user_model.objects.create_user("helper", password="x-long-Password-1")
    staff.groups.add(Group.objects.get(name="Staff"))
    TOTPDevice.objects.create(user=staff, name="phone", confirmed=True)
    client.force_login(staff)
    from django_otp import DEVICE_ID_SESSION_KEY

    s = client.session
    s[DEVICE_ID_SESSION_KEY] = TOTPDevice.objects.get(user=staff).persistent_id
    s.save()
    assert client.get(reverse("capital:overview")).status_code == 403
    assert b"Profit after all expenses" not in client.get(reverse("core:dashboard")).content


def test_profit_before_and_after_go_live_add_up(flush_constraints):
    capital("100000", date(2017, 1, 1))
    loan = Loan.objects.create(lender="SBI", principal=D("50000"), start_date=date(2020, 1, 1))
    services.record_loan_transaction(LoanTransaction(loan=loan, type="disbursement", txn_date=date(2020, 1, 1), principal_part=D("50000"), payment_method=pm("Bank transfer")))
    services.record_loan_transaction(LoanTransaction(loan=loan, type="repayment", txn_date=date(2026, 11, 5), principal_part=D("10000"), interest_part=D("4000"), payment_method=pm("Bank transfer")))
    services.record_opening_balances(OpeningBalance(as_of=date(2026, 12, 1), bank=D("150000")))
    flush_constraints()
    s = owner_summary(date(2026, 12, 1))
    # Worth: 1,50,000 bank - 40,000 loan = 1,10,000; profit = 1,10,000 - 1,00,000 = 10,000 (after the 4,000 interest)
    assert s["total_profit"] == D("10000.00")
    assert s["profit_before_system"] == D("10000.00")
    assert s["profit_since_system"] == D("0.00")
