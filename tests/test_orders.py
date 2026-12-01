"""Online orders: cart helpers and place_order service."""
from decimal import Decimal as D

import pytest

from apps.catalogue.models import Brand, Category, Product, ProductVariant
from apps.orders import cart as cart_mod
from apps.orders import services
from apps.orders.models import OnlineOrder, OnlineOrderLine

pytestmark = pytest.mark.django_db


def _variant(price="500", qty=10, online=True):
    cat, _ = Category.objects.get_or_create(name="Accessories", defaults={"show_online": True})
    brand, _ = Brand.objects.get_or_create(name="Generic")
    prod = Product.objects.create(name=f"Cable {price}", category=cat, brand=brand, show_online=online)
    return ProductVariant.objects.create(product=prod, sale_price=D(price), qty_on_hand=qty)


def test_add_to_cart(client):
    v = _variant()
    session = client.session
    cart_mod.add(session, v.pk, 2)
    session.save()
    assert cart_mod.count(session) == 2


def test_cart_lines(client):
    v = _variant("300")
    session = client.session
    cart_mod.add(session, v.pk, 3)
    session.save()
    items = cart_mod.lines(session)
    assert len(items) == 1
    assert items[0]["line_total"] == D("900")


def test_cart_total(client):
    v1, v2 = _variant("100"), _variant("200")
    session = client.session
    cart_mod.add(session, v1.pk, 2)
    cart_mod.add(session, v2.pk, 1)
    session.save()
    assert cart_mod.total(session) == D("400")


def test_cart_remove(client):
    v = _variant()
    session = client.session
    cart_mod.add(session, v.pk, 2)
    cart_mod.remove(session, v.pk)
    session.save()
    assert cart_mod.count(session) == 0


def test_place_order_creates_record(client):
    v = _variant("1000")
    session = client.session
    cart_mod.add(session, v.pk, 2)
    session.save()
    order = services.place_order(
        session,
        customer_name="Ravi",
        customer_phone="9876543210",
        customer_address="12 Main St, Muzaffarnagar",
        payment_type=OnlineOrder.PaymentType.COD,
    )
    assert order.number.startswith("ORD/")
    assert order.total == D("2000")
    assert OnlineOrderLine.objects.filter(order=order).count() == 1


def test_place_order_clears_cart(client):
    v = _variant()
    session = client.session
    cart_mod.add(session, v.pk, 1)
    session.save()
    services.place_order(
        session,
        customer_name="Priya",
        customer_phone="9123456789",
        customer_address="Flat 3B",
        payment_type=OnlineOrder.PaymentType.UPI,
    )
    assert cart_mod.count(session) == 0


def test_place_order_empty_cart_raises(client):
    session = client.session
    with pytest.raises(ValueError, match="Cart is empty"):
        services.place_order(
            session,
            customer_name="X",
            customer_phone="9000000000",
            customer_address="Somewhere",
            payment_type=OnlineOrder.PaymentType.COD,
        )


def test_order_status_default_pending():
    v = _variant()
    from apps.catalogue.models import Category
    order = OnlineOrder.objects.create(
        number="ORD/26-27/00001",
        customer_name="Test",
        customer_phone="9000000000",
        customer_address="Test",
        total=D("500"),
    )
    assert order.status == OnlineOrder.Status.PENDING
