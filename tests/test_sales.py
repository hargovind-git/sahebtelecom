from datetime import date
from decimal import Decimal as D

import pytest

from apps.catalogue.models import Service
from apps.inventory import services as stock
from apps.inventory.models import SerialItem
from apps.ledger.services import LedgerError, balance, income_statement
from apps.purchases import services as buy
from apps.sales import services as sell
from apps.sales.services import SaleItem

from .factories import customer, fund, pm, supplier, variant

pytestmark = pytest.mark.django_db
DAY = date(2026, 3, 2)
IMEI = "356789012345671"


@pytest.fixture
def shop():
    cable = variant("Cable", price="199")
    phone = variant("Redmi 13", serial=True, price="13499")
    buy.record_bill(supplier=supplier(), bill_date=date(2026, 3, 1), lines=[
        buy.BillLine(cable, 10, D("80")),
        buy.BillLine(phone, 1, D("11800"), [stock.SerialIn(imei1=IMEI)]),
    ])
    screen = Service.objects.create(name="Screen replacement labour", default_price=D("500"))
    return cable, phone, screen


def test_cash_sale_profit_is_exact(shop, flush_constraints):
    cable, phone, screen = shop
    inv = sell.create_invoice(invoice_date=DAY, items=[SaleItem(variant=cable, qty=2), SaleItem(variant=phone, imei=IMEI, unit_price=D("13200"))],
                              payments=[(pm("Cash"), D("3000"), ""), (pm("UPI"), D("10598"), "UPI123")])
    flush_constraints()
    assert inv.total == D("13598.00") and inv.cost_total == D("11960.00")
    pl = income_statement(start=DAY, end=DAY)
    assert pl["revenue"] == D("13598.00") and pl["cogs"] == D("11960.00") and pl["gross_profit"] == D("1638.00")
    assert balance("1010") == D("3000.00") and balance("1030") == D("10598.00")
    assert SerialItem.objects.get(imei1=IMEI).status == "sold"
    assert stock.stock_check()["difference"] == 0


def test_udhaar_needs_a_customer_and_is_tracked(shop, flush_constraints):
    cable, _, _ = shop
    with pytest.raises(LedgerError, match="Add the customer's name and phone"):
        sell.create_invoice(invoice_date=DAY, items=[SaleItem(variant=cable, qty=1)])
    ravi = customer()
    inv = sell.create_invoice(invoice_date=DAY, customer=ravi, items=[SaleItem(variant=cable, qty=3)], payments=[(pm("Cash"), D("200"), "")])
    flush_constraints()
    assert sell.customer_due(ravi) == D("397.00") and sell.invoice_due(inv) == D("397.00")
    with pytest.raises(LedgerError, match="owes only ₹397"):
        sell.receive_payment(customer=ravi, amount=D("500"), payment_method=pm("Cash"), received_on=DAY)
    sell.receive_payment(customer=ravi, amount=D("397"), payment_method=pm("UPI"), received_on=DAY)
    flush_constraints()
    assert sell.customer_due(ravi) == 0


def test_discounts_round_off_and_labour(shop, flush_constraints):
    cable, _, screen = shop
    inv = sell.create_invoice(invoice_date=DAY, items=[SaleItem(variant=cable, qty=1, discount=D("9.50")), SaleItem(service=screen)],
                              bill_discount=D("40"), payments=[(pm("Cash"), D("650"), "")])
    flush_constraints()
    # 189.50 + 500 = 689.50 - 40 = 649.50 -> rounded 650
    assert inv.items_total == D("689.50") and inv.round_off == D("0.50") and inv.total == D("650.00")
    assert balance("4020") == D("470.99") and balance("4010") == D("178.51")  # bill discount shared by value
    assert balance("4090") == D("0.50")


def test_phone_needs_its_imei_and_cannot_be_sold_twice(shop):
    _, phone, _ = shop
    with pytest.raises(LedgerError, match="Enter the IMEI"):
        sell.create_invoice(invoice_date=DAY, items=[SaleItem(variant=phone)], payments=[(pm("Cash"), D("13499"), "")])
    sell.create_invoice(invoice_date=DAY, items=[SaleItem(variant=phone, imei=IMEI)], payments=[(pm("Cash"), D("13499"), "")])
    with pytest.raises(LedgerError):
        sell.create_invoice(invoice_date=DAY, items=[SaleItem(variant=phone, imei=IMEI)], payments=[(pm("Cash"), D("13499"), "")])


def test_overpayment_is_refused(shop):
    cable, _, _ = shop
    with pytest.raises(LedgerError, match="more than the bill"):
        sell.create_invoice(invoice_date=DAY, items=[SaleItem(variant=cable)], payments=[(pm("Cash"), D("500"), "")])


def test_return_good_item_with_cash_refund(shop, flush_constraints):
    cable, _, _ = shop
    inv = sell.create_invoice(invoice_date=DAY, items=[SaleItem(variant=cable, qty=2)], payments=[(pm("Cash"), D("398"), "")])
    line = inv.lines.get()
    sell.return_items(line=line, qty=1, returned_on=DAY, refund_amount=D("199"), refund_method=pm("Cash"))
    flush_constraints()
    cable.refresh_from_db()
    assert cable.qty_on_hand == 9
    pl = income_statement(start=DAY, end=DAY)
    assert pl["revenue"] == D("199.00") and pl["cogs"] == D("80.00")
    assert balance("1010") == D("199.00")
    with pytest.raises(LedgerError, match="Only 1 of this item"):
        sell.return_items(line=line, qty=2, returned_on=DAY, refund_amount=D("1"), refund_method=pm("Cash"))
    assert stock.stock_check()["difference"] == 0


def test_return_reduces_udhaar_and_damaged_phone_stays_out(shop, flush_constraints):
    _, phone, _ = shop
    ravi = customer()
    inv = sell.create_invoice(invoice_date=DAY, customer=ravi, items=[SaleItem(variant=phone, imei=IMEI)])
    sell.return_items(line=inv.lines.get(), qty=1, returned_on=DAY, refund_amount=D("13499"), restock="damaged")
    flush_constraints()
    assert sell.customer_due(ravi) == 0
    assert SerialItem.objects.get(imei1=IMEI).status == "damaged"
    assert income_statement(start=DAY, end=DAY)["net_profit"] == D("-11800.00")  # phone lost at cost
    assert stock.stock_check()["difference"] == 0


def test_cancel_bill_puts_everything_back(shop, flush_constraints):
    cable, phone, _ = shop
    fund("1000", method="Cash")
    inv = sell.create_invoice(invoice_date=DAY, customer=customer(), items=[SaleItem(variant=cable), SaleItem(variant=phone, imei=IMEI)],
                              payments=[(pm("Cash"), D("1000"), "")])
    sell.cancel_invoice(inv, reason="Wrong customer")
    flush_constraints()
    assert SerialItem.objects.get(imei1=IMEI).status == "in_stock"
    cable.refresh_from_db()
    assert cable.qty_on_hand == 10
    assert balance("1010") == D("1000.00") and balance("1100") == 0
    assert income_statement(start=date(2026, 1, 1), end=date(2026, 12, 31))["net_profit"] == 0
    assert stock.stock_check()["difference"] == 0
