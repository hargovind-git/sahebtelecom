"""Online shop screen tests."""
from decimal import Decimal as D

import pytest
from django.test import Client
from django.urls import reverse

from apps.catalogue.models import Brand, Category, Product, ProductVariant
from apps.core.models import BusinessSettings
from apps.orders.models import OnlineOrder

from .test_phase3_screens import JARGON, oc, staff_client  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def anon():
    return Client()


@pytest.fixture(autouse=True)
def biz():
    BusinessSettings.objects.update_or_create(pk=1, defaults={"trade_name": "Saheb Telecom", "whatsapp": "919876543210"})


def _variant(name="Type-C Cable", price="199", qty=5, online=True):
    cat, _ = Category.objects.get_or_create(name="Accessories", defaults={"show_online": True})
    brand, _ = Brand.objects.get_or_create(name="Generic")
    prod, _ = Product.objects.get_or_create(name=name, defaults={"category": cat, "brand": brand, "show_online": online})
    v, _ = ProductVariant.objects.get_or_create(product=prod, name="Standard", defaults={"sale_price": D(price), "qty_on_hand": qty})
    return v


def test_shop_loads(anon):
    r = anon.get(reverse("orders:shop"))
    assert r.status_code == 200


def test_shop_shows_product(anon):
    _variant("Earphones", "299")
    r = anon.get(reverse("orders:shop"))
    assert b"Earphones" in r.content


def test_shop_hides_offline_product(anon):
    _variant("Hidden item", "100", online=False)
    r = anon.get(reverse("orders:shop"))
    assert b"Hidden item" not in r.content


def test_product_detail_loads(anon):
    v = _variant()
    r = anon.get(reverse("orders:product_detail", args=[v.product.slug]))
    assert r.status_code == 200
    assert v.label.encode() in r.content


def test_add_to_cart(anon):
    v = _variant()
    r = anon.post(reverse("orders:cart_add", args=[v.pk]), {"qty": "2"})
    assert r.status_code == 302
    r2 = anon.get(reverse("orders:cart"))
    assert b"Type-C Cable" in r2.content


def test_cart_empty_state(anon):
    r = anon.get(reverse("orders:cart"))
    assert r.status_code == 200
    assert b"empty" in r.content.lower()


def test_checkout_redirects_if_empty_cart(anon):
    r = anon.get(reverse("orders:checkout"))
    assert r.status_code == 302


def test_full_checkout_flow(anon):
    v = _variant()
    anon.post(reverse("orders:cart_add", args=[v.pk]), {"qty": "1"})
    r = anon.post(reverse("orders:checkout"), {
        "customer_name": "Rahul",
        "customer_phone": "9876543210",
        "customer_address": "12 Main St",
        "payment_type": "cod",
        "customer_note": "",
    })
    assert r.status_code == 302
    order = OnlineOrder.objects.get()
    assert order.number.startswith("ORD/")
    assert order.status == OnlineOrder.Status.PENDING


def test_confirmation_page(anon):
    order = OnlineOrder.objects.create(
        number="ORD/26-27/00001",
        customer_name="Priya",
        customer_phone="9123456789",
        customer_address="Flat 3B",
        total=D("199"),
    )
    r = anon.get(reverse("orders:confirmation", args=[order.number]))
    assert r.status_code == 200
    assert b"Priya" in r.content


def test_erp_orders_requires_owner(staff_client):
    r = staff_client.get(reverse("orders:erp_list"))
    assert r.status_code in (302, 403)


def test_erp_orders_accessible_to_owner(oc):
    r = oc.get(reverse("orders:erp_list"))
    assert r.status_code == 200


def test_no_jargon_on_shop_pages(anon):
    _variant()
    for path in (reverse("orders:shop"), reverse("orders:cart")):
        content = anon.get(path).content.lower()
        for word in JARGON:
            assert word not in content, f"Jargon {word!r} found on {path}"
