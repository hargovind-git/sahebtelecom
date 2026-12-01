"""Reports page tests."""
from datetime import date
from decimal import Decimal as D

import pytest
from django.urls import reverse

from apps.catalogue.models import Brand, Category, Product, ProductVariant
from apps.core.models import BusinessSettings
from apps.expenses.models import Expense
from apps.capital.models import PaymentMethod

from .test_phase3_screens import oc, staff_client  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def biz():
    BusinessSettings.objects.update_or_create(pk=1, defaults={"trade_name": "Saheb Telecom", "whatsapp": "919876543210"})


def _pm():
    pm, _ = PaymentMethod.objects.get_or_create(name="Cash", defaults={"account_code": "1010"})
    return pm


def _variant(name="Earphones", price="299"):
    cat, _ = Category.objects.get_or_create(name="Accessories", defaults={"show_online": True})
    brand, _ = Brand.objects.get_or_create(name="Generic")
    prod, _ = Product.objects.get_or_create(name=name, defaults={"category": cat, "brand": brand})
    v, _ = ProductVariant.objects.get_or_create(product=prod, name="Standard", defaults={"sale_price": D(price), "qty_on_hand": 2, "reorder_level": 5})
    return v


def test_reports_requires_login(client):
    r = client.get(reverse("core:reports"))
    assert r.status_code == 302


def test_reports_requires_owner(staff_client):
    r = staff_client.get(reverse("core:reports"))
    assert r.status_code in (302, 403)


def test_reports_loads_for_owner(oc):
    r = oc.get(reverse("core:reports"))
    assert r.status_code == 200


def test_reports_shows_zero_sales_on_empty_db(oc):
    r = oc.get(reverse("core:reports"))
    assert r.status_code == 200
    assert "₹0" in r.content.decode() or "0.00" in r.content.decode()


def test_reports_expense_breakdown(oc):
    pm = _pm()
    Expense.objects.create(
        number="EXP/26-27/00001",
        expense_date=date.today(),
        category="6010",
        amount=D("5000"),
        payment_method=pm,
    )
    r = oc.get(reverse("core:reports"))
    assert r.status_code == 200
    assert b"Rent" in r.content
    assert b"5,000" in r.content


def test_reports_low_stock_shown(oc):
    _variant()  # qty_on_hand=2, reorder_level=5 → is_low
    r = oc.get(reverse("core:reports"))
    assert r.status_code == 200
    assert b"Earphones" in r.content


def test_reports_date_range_filter(oc):
    r = oc.get(reverse("core:reports") + "?start=2026-01-01&end=2026-01-31")
    assert r.status_code == 200
    assert b"1 Jan 2026" in r.content or b"Jan 2026" in r.content


def test_reports_no_jargon(oc):
    jargon = [b"debit", b"credit note", b"ledger", b"journal", b"equity", b"cogs"]
    r = oc.get(reverse("core:reports"))
    content = r.content.lower()
    for word in jargon:
        assert word not in content, f"Jargon {word!r} found on reports page"
