from datetime import date
from decimal import Decimal as D

import pytest

from apps.inventory import services as stock
from apps.inventory.models import SerialItem, StockAdjustment
from apps.ledger.services import LedgerError, balance, income_statement
from apps.purchases import services as buy
from apps.purchases.services import BillLine

from .factories import customer, fund, pm, supplier, variant

pytestmark = pytest.mark.django_db
DAY = date(2026, 3, 1)
IMEI_A, IMEI_B = "356789012345671", "356789012345672"


def books_match_items():
    check = stock.stock_check()
    assert check["difference"] == 0, check
    return check


def test_bill_with_freight_spreads_cost_and_creates_supplier_due(flush_constraints):
    cable, charger = variant("Cable"), variant("Charger")
    s = supplier()
    bill = buy.record_bill(supplier=s, bill_date=DAY, freight=D("100"),
                           lines=[BillLine(cable, 10, D("50")), BillLine(charger, 5, D("300"))])
    flush_constraints()
    # Items 500 + 1,500 = 2,000; freight 100 shared 25 / 75
    cable.refresh_from_db(); charger.refresh_from_db()
    assert cable.avg_cost == D("52.50") and charger.avg_cost == D("315.00")
    assert bill.total == D("2100.00") and bill.items_total == D("2000.00")
    assert buy.supplier_due(s) == D("2100.00")
    assert books_match_items()["books"] == D("2100.00")


def test_weighted_average_cost_and_no_paise_drift(flush_constraints):
    v = variant()
    s = supplier()
    buy.record_bill(supplier=s, bill_date=DAY, lines=[BillLine(v, 3, D("10"))])
    buy.record_bill(supplier=s, bill_date=DAY, lines=[BillLine(v, 1, D("11"))])
    v.refresh_from_db()
    assert v.stock_value == D("41.00") and v.avg_cost == D("10.25")
    taken = [stock.issue(v, qty=1, on=DAY, type_="sale", source_type="t", source_id=i) for i in range(4)]
    v.refresh_from_db()
    assert sum(taken) == D("41.00") and v.stock_value == 0 and v.qty_on_hand == 0
    with pytest.raises(LedgerError, match="Only 0 of"):
        stock.issue(v, qty=1, on=DAY, type_="sale", source_type="t", source_id=9)


def test_imei_items_need_one_number_each_and_keep_their_own_cost(flush_constraints):
    phone = variant("Redmi 13", serial=True, price="12000")
    s = supplier()
    with pytest.raises(LedgerError, match="one IMEI or serial number per piece"):
        buy.record_bill(supplier=s, bill_date=DAY, lines=[BillLine(phone, 2, D("10000"), [stock.SerialIn(imei1=IMEI_A)])])
    with pytest.raises(LedgerError, match="exactly 15 digits"):
        buy.record_bill(supplier=s, bill_date=DAY, lines=[BillLine(phone, 1, D("10000"), [stock.SerialIn(imei1="1234")])])
    buy.record_bill(supplier=s, bill_date=DAY, lines=[BillLine(phone, 2, D("10000"), [stock.SerialIn(imei1=IMEI_A), stock.SerialIn(imei1=IMEI_B, unit_cost=D("10400"))])])
    with pytest.raises(LedgerError, match="already in stock"):
        buy.record_bill(supplier=s, bill_date=DAY, lines=[BillLine(phone, 1, D("10000"), [stock.SerialIn(imei1=IMEI_A)])])
    b = SerialItem.objects.get(imei1=IMEI_B)
    cost = stock.issue(phone, qty=1, on=DAY, type_="sale", source_type="t", source_id=1, serial_ids=[b.pk])
    assert cost == D("10400.00")
    b.refresh_from_db()
    assert b.status == "sold"


def test_pay_supplier_cannot_overdraw_and_reduces_due(flush_constraints):
    v, s = variant(), supplier()
    buy.record_bill(supplier=s, bill_date=DAY, lines=[BillLine(v, 10, D("100"))])
    with pytest.raises(LedgerError, match="Only ₹0 is in"):
        buy.pay_supplier(supplier=s, paid_on=DAY, amount=D("500"), payment_method=pm("Cash"))
    fund()
    buy.pay_supplier(supplier=s, paid_on=DAY, amount=D("600"), payment_method=pm())
    flush_constraints()
    assert buy.supplier_due(s) == D("400.00")


def test_paid_at_once_bill(flush_constraints):
    fund()
    v, s = variant(), supplier()
    buy.record_bill(supplier=s, bill_date=DAY, lines=[BillLine(v, 4, D("250"))], paid_now=D("1000"), payment_method=pm())
    flush_constraints()
    assert buy.supplier_due(s) == 0
    assert balance("1020") == D("499000.00")


def test_return_to_supplier_at_less_than_cost_books_a_loss(flush_constraints):
    v, s = variant(), supplier()
    buy.record_bill(supplier=s, bill_date=DAY, lines=[BillLine(v, 10, D("100"))])
    buy.return_to_supplier(supplier=s, returned_on=DAY, variant=v, qty=2, credit_amount=D("150"))
    flush_constraints()
    assert buy.supplier_due(s) == D("850.00")
    assert income_statement(start=DAY, end=DAY)["net_profit"] == D("-50.00")
    books_match_items()


def test_cancel_bill_only_while_stock_is_untouched(flush_constraints):
    v, s = variant(), supplier()
    bill = buy.record_bill(supplier=s, bill_date=DAY, lines=[BillLine(v, 5, D("100"))])
    stock.issue(v, qty=1, on=DAY, type_="sale", source_type="t", source_id=1)
    with pytest.raises(LedgerError, match="already sold or used"):
        buy.cancel_bill(bill, reason="wrong")
    bill2 = buy.record_bill(supplier=s, bill_date=DAY, lines=[BillLine(variant("Glass"), 3, D("40"))])
    buy.cancel_bill(bill2, reason="Entered twice")
    flush_constraints()
    bill2.refresh_from_db()
    assert bill2.status == "cancelled" and buy.supplier_due(s) == D("500.00")


def test_buyback_records_used_phone_with_id(flush_constraints):
    fund("20000", method="Cash")
    phone = variant("iPhone 11 64GB (used)", serial=True, price="18000")
    bb = buy.record_buyback(seller=customer(), bought_on=DAY, variant=phone, imei1=IMEI_A, id_type="aadhaar",
                            id_number_last4="1234", amount=D("12000"), payment_method=pm("Cash"))
    flush_constraints()
    assert bb.serial.condition == "used" and bb.serial.unit_cost == D("12000.00")
    assert balance("1010") == D("8000.00")
    books_match_items()
    with pytest.raises(LedgerError, match="IMEI"):
        buy.record_buyback(seller=customer(), bought_on=DAY, variant=variant("Cable"), imei1=IMEI_B, id_type="pan",
                           id_number_last4="9999", amount=D("10"), payment_method=pm("Cash"))
    buy.cancel_buyback(bb, reason="Seller took it back")
    flush_constraints()
    assert balance("1010") == D("20000.00")
    books_match_items()


def test_damage_and_found_stock(flush_constraints):
    v, s = variant(), supplier()
    buy.record_bill(supplier=s, bill_date=DAY, lines=[BillLine(v, 10, D("100"))])
    stock.adjust(StockAdjustment(variant=v, adjusted_on=DAY, reason="damage", qty=2))
    stock.adjust(StockAdjustment(variant=v, adjusted_on=DAY, reason="found", qty=1))
    flush_constraints()
    v.refresh_from_db()
    assert v.qty_on_hand == 9 and v.stock_value == D("900.00")
    assert income_statement(start=DAY, end=DAY)["net_profit"] == D("-100.00")
    books_match_items()


def test_starting_stock_item_by_item_then_match_books(flush_constraints):
    from apps.capital import services as cap
    from apps.capital.models import OpeningBalance

    cap.record_opening_balances(OpeningBalance(as_of=date(2026, 4, 1), stock_value=D("5000")))
    v = variant()
    stock.add_starting_stock(v, qty=20, unit_cost=D("240"), on=date(2026, 3, 31))
    assert stock.stock_check()["difference"] == D("-200.00")
    stock.match_books_to_items(on=date(2026, 3, 31))
    flush_constraints()
    books_match_items()
    assert balance("3030") == D("4800.00")
