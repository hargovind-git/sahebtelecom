"""Session-based shopping cart helpers."""
from decimal import Decimal

from apps.catalogue.models import ProductVariant

CART_KEY = "cart"


def _cart(session) -> dict:
    return session.setdefault(CART_KEY, {})


def add(session, variant_id: int, qty: int = 1):
    cart = _cart(session)
    key = str(variant_id)
    cart[key] = cart.get(key, 0) + qty
    session.modified = True


def remove(session, variant_id: int):
    cart = _cart(session)
    cart.pop(str(variant_id), None)
    session.modified = True


def update(session, variant_id: int, qty: int):
    if qty <= 0:
        remove(session, variant_id)
        return
    cart = _cart(session)
    cart[str(variant_id)] = qty
    session.modified = True


def clear(session):
    session[CART_KEY] = {}
    session.modified = True


def count(session) -> int:
    return sum(_cart(session).values())


def lines(session) -> list[dict]:
    """Return list of {variant, qty, unit_price, line_total} dicts, skipping missing variants."""
    cart = _cart(session)
    if not cart:
        return []
    ids = [int(k) for k in cart]
    variants = {v.pk: v for v in ProductVariant.objects.filter(pk__in=ids).select_related("product")}
    result = []
    for vid, qty in cart.items():
        v = variants.get(int(vid))
        if v:
            unit = v.sale_price
            result.append({"variant": v, "qty": qty, "unit_price": unit, "line_total": unit * qty})
    return result


def total(session) -> Decimal:
    return sum(item["line_total"] for item in lines(session)) or Decimal("0.00")
