from django.db import transaction
from django.utils import timezone

from apps.core.models import NumberSeries

from . import cart as cart_mod
from .models import OnlineOrder, OnlineOrderLine


@transaction.atomic
def place_order(session, *, customer_name: str, customer_phone: str,
                customer_address: str, payment_type: str, customer_note: str = "") -> OnlineOrder:
    items = cart_mod.lines(session)
    if not items:
        raise ValueError("Cart is empty.")
    order_total = sum(item["line_total"] for item in items)
    order = OnlineOrder(
        customer_name=customer_name,
        customer_phone=customer_phone,
        customer_address=customer_address,
        payment_type=payment_type,
        customer_note=customer_note,
        total=order_total,
    )
    order.number = NumberSeries.next("order", timezone.localdate())
    order.save()
    for item in items:
        OnlineOrderLine.objects.create(
            order=order,
            variant=item["variant"],
            qty=item["qty"],
            unit_price=item["unit_price"],
            line_total=item["line_total"],
        )
    cart_mod.clear(session)
    return order
