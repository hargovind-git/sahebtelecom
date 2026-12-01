"""Every stock change goes through receive() or issue().

Costing:
- normal items: weighted average. Receiving adds value; issuing takes out
  qty × average cost (the last piece takes whatever value is left, so no paise drift);
- IMEI / serial items: each piece carries its own cost and leaves at exactly that cost.

These functions change stock only. The caller posts the matching ledger entry, so the
Inventory account always equals the sum of every item's stock value.
"""

from dataclasses import dataclass
from decimal import Decimal

from django.db import IntegrityError, transaction

from apps.catalogue.models import ProductVariant
from apps.ledger.models import ZERO
from apps.ledger.services import LedgerError, Line, balance, post_entry

from .models import SerialItem, StockAdjustment, StockMovement

PAISE = Decimal("0.01")


class StockError(LedgerError):
    """A stock rule was broken (not enough stock, IMEI problems...). Nothing was saved."""


@dataclass
class SerialIn:
    imei1: str = ""
    imei2: str = ""
    serial_no: str = ""
    unit_cost: Decimal | None = None  # defaults to the line's unit cost
    condition: str = SerialItem.Condition.NEW


def _clean_imei(value: str) -> str:
    value = (value or "").strip().replace(" ", "")
    if value and not (value.isdigit() and len(value) == 15):
        raise StockError(f"IMEI {value} should be exactly 15 digits.")
    return value


def _lock(variant) -> ProductVariant:
    return ProductVariant.objects.select_related("product").select_for_update().get(pk=variant.pk)


def _move(v: ProductVariant, *, on, type_, qty, value, source_type, source_id, serial=None, note=""):
    v.qty_on_hand += qty
    v.stock_value = (v.stock_value + value).quantize(PAISE)
    if v.qty_on_hand < 0:
        raise StockError(f"Not enough stock of {v.label}.")
    if v.qty_on_hand == 0 and v.stock_value != 0:
        raise StockError(f"Stock value of {v.label} would not be zero when no pieces are left.")
    v.save(update_fields=["qty_on_hand", "stock_value", "updated_at"])
    return StockMovement.objects.create(
        variant=v, moved_on=on, type=type_, qty=qty, value=value, serial=serial,
        source_type=source_type, source_id=str(source_id), qty_after=v.qty_on_hand, value_after=v.stock_value, note=note,
    )


@transaction.atomic
def receive(variant, *, qty: int, unit_cost: Decimal, on, type_, source_type, source_id, serials: list[SerialIn] | None = None, note="") -> Decimal:
    """Add stock. Returns the total cost value added."""
    v = _lock(variant)
    unit_cost = Decimal(unit_cost).quantize(PAISE)
    if qty <= 0:
        raise StockError("Quantity must be at least 1.")
    if unit_cost < 0:
        raise StockError("Cost cannot be negative.")
    serials = serials or []
    if v.product.track_serial:
        if len(serials) != qty:
            raise StockError(f"{v.label} needs one IMEI or serial number per piece: {qty} pieces but {len(serials)} numbers given.")
        total = ZERO
        seen = set()
        for s in serials:
            imei1, imei2 = _clean_imei(s.imei1), _clean_imei(s.imei2)
            number = imei1 or s.serial_no.strip()
            if not number:
                raise StockError(f"Each piece of {v.label} needs an IMEI or serial number.")
            if number in seen:
                raise StockError(f"{number} is entered twice.")
            seen.add(number)
            if imei1 and SerialItem.objects.filter(imei1=imei1, status=SerialItem.Status.IN_STOCK).exists():
                raise StockError(f"IMEI {imei1} is already in stock.")
            cost = Decimal(s.unit_cost if s.unit_cost is not None else unit_cost).quantize(PAISE)
            try:
                with transaction.atomic():
                    item = SerialItem.objects.create(
                        variant=v, imei1=imei1, imei2=imei2, serial_no=s.serial_no.strip(), unit_cost=cost,
                        condition=s.condition, source_type=source_type, source_id=str(source_id),
                    )
            except IntegrityError as exc:
                raise StockError(f"IMEI {imei1} is already in stock.") from exc
            _move(v, on=on, type_=type_, qty=1, value=cost, source_type=source_type, source_id=source_id, serial=item, note=note)
            total += cost
        return total
    if serials:
        raise StockError(f"{v.label} is not set up for IMEI tracking; remove the numbers or change the product.")
    value = (unit_cost * qty).quantize(PAISE)
    _move(v, on=on, type_=type_, qty=qty, value=value, source_type=source_type, source_id=source_id, note=note)
    return value


@transaction.atomic
def issue(variant, *, qty: int, on, type_, source_type, source_id, serial_ids: list[int] | None = None, new_status=SerialItem.Status.SOLD, note="") -> Decimal:
    """Take stock out. Returns the total cost value removed (the cost of goods)."""
    v = _lock(variant)
    if qty <= 0:
        raise StockError("Quantity must be at least 1.")
    if qty > v.qty_on_hand:
        raise StockError(f"Only {v.qty_on_hand} of {v.label} in stock.")
    if v.product.track_serial:
        serial_ids = serial_ids or []
        if len(serial_ids) != qty:
            raise StockError(f"Choose which {qty} piece(s) of {v.label} by IMEI or serial number.")
        items = list(SerialItem.objects.select_for_update().filter(pk__in=serial_ids, variant=v, status=SerialItem.Status.IN_STOCK))
        if len(items) != qty:
            raise StockError(f"Some chosen pieces of {v.label} are not in stock.")
        total = ZERO
        for item in items:
            item.status = new_status
            item.save(update_fields=["status", "updated_at"])
            _move(v, on=on, type_=type_, qty=-1, value=-item.unit_cost, source_type=source_type, source_id=source_id, serial=item, note=note)
            total += item.unit_cost
        return total
    if qty == v.qty_on_hand:
        value = v.stock_value  # last pieces take what is left
    else:
        value = (v.stock_value / v.qty_on_hand * qty).quantize(PAISE)
    _move(v, on=on, type_=type_, qty=-qty, value=-value, source_type=source_type, source_id=source_id, note=note)
    return value


@transaction.atomic
def remove_exact(variant, *, qty: int, value: Decimal, on, type_, source_type, source_id, serial_ids=None, note=""):
    """Undo a receipt at the exact value it came in with (cancelling a purchase or buyback)."""
    v = _lock(variant)
    if v.product.track_serial:
        items = list(SerialItem.objects.select_for_update().filter(pk__in=serial_ids or [], variant=v))
        if any(i.status != SerialItem.Status.IN_STOCK for i in items) or len(items) != qty:
            raise StockError(f"Some pieces of {v.label} from this entry are already sold or used, so it cannot be cancelled.")
        for item in items:
            item.status = SerialItem.Status.REMOVED
            item.save(update_fields=["status", "updated_at"])
            _move(v, on=on, type_=type_, qty=-1, value=-item.unit_cost, source_type=source_type, source_id=source_id, serial=item, note=note)
        return
    if qty > v.qty_on_hand or value > v.stock_value:
        raise StockError(f"Some of {v.label} from this entry is already sold or used, so it cannot be cancelled.")
    _move(v, on=on, type_=type_, qty=-qty, value=-value, source_type=source_type, source_id=source_id, note=note)


# ---- Adjustments (owner) ------------------------------------------------------------


@transaction.atomic
def adjust(adj: StockAdjustment, user=None) -> StockAdjustment:
    """Damaged, lost or found-extra stock. Losses reduce profit; found stock adds back at average cost."""
    v = _lock(adj.variant)
    adj.created_by = adj.updated_by = user if (user and user.pk) else None
    adj.save()
    if adj.reason == StockAdjustment.Reason.FOUND:
        if v.product.track_serial:
            raise StockError("For IMEI items, add the found piece through a purchase or starting stock entry.")
        unit = v.avg_cost
        if unit <= 0:
            raise StockError(f"{v.label} has no average cost yet; add it through a purchase instead.")
        value = receive(v, qty=adj.qty, unit_cost=unit, on=adj.adjusted_on, type_=StockMovement.Type.FOUND, source_type="adjustment", source_id=adj.pk, note=adj.note)
        lines = [Line("1200", debit=value), Line("6100", credit=value, memo="Stock found extra")]
    else:
        serial_ids = [adj.serial_id] if adj.serial_id else None
        value = issue(v, qty=adj.qty, on=adj.adjusted_on, type_=StockMovement.Type.DAMAGE, source_type="adjustment", source_id=adj.pk,
                      serial_ids=serial_ids, new_status=SerialItem.Status.DAMAGED, note=adj.note)
        lines = [Line("6100", debit=value, memo=adj.get_reason_display()), Line("1200", credit=value)]
    adj.value = value
    if value:
        adj.journal_entry = post_entry(entry_date=adj.adjusted_on, narration=f"Stock {adj.get_reason_display().lower()}: {v.label}",
                                       lines=lines, source_type="adjustment", source_id=adj.pk, user=user)
    adj.save(update_fields=["value", "journal_entry"])
    return adj


@transaction.atomic
def add_starting_stock(variant, *, qty, unit_cost, on, serials=None, user=None) -> Decimal:
    """Items already on the shelf on the start date. Their value is already inside the
    starting balances total, so nothing is posted here; use match_books_to_items() after."""
    return receive(variant, qty=qty, unit_cost=unit_cost, on=on, type_=StockMovement.Type.OPENING,
                   source_type="opening", source_id=variant.pk, serials=serials)


def items_total_value() -> Decimal:
    return sum(ProductVariant.objects.values_list("stock_value", flat=True), ZERO)


def stock_check() -> dict:
    """Compare the item list with the books. They should be equal."""
    items = items_total_value()
    books = balance("1200")
    return {"items": items, "books": books, "difference": items - books}


@transaction.atomic
def match_books_to_items(*, on, user=None):
    """After entering starting stock item by item, make the books' stock value equal the
    item list. The difference adjusts the profit kept before the start date."""
    check = stock_check()
    diff = check["difference"]
    if not diff:
        raise StockError("Books and item list already match.")
    if diff > 0:
        lines = [Line("1200", debit=diff), Line("3030", credit=diff, memo="Starting stock counted item by item")]
    else:
        lines = [Line("3030", debit=-diff, memo="Starting stock counted item by item"), Line("1200", credit=-diff)]
    return post_entry(entry_date=on, narration="Starting stock value matched to item list", lines=lines, source_type="stock_match", user=user)


@transaction.atomic
def return_in(variant, *, qty: int, unit_cost: Decimal, on, source_type, source_id, serial: SerialItem | None = None, note="") -> Decimal:
    """A sold piece comes back onto the shelf at the cost it left with."""
    if serial is not None:
        v = _lock(variant)
        item = SerialItem.objects.select_for_update().get(pk=serial.pk)
        if item.status != SerialItem.Status.SOLD:
            raise StockError(f"{item.number} is not marked as sold.")
        item.status = SerialItem.Status.IN_STOCK
        item.save(update_fields=["status", "updated_at"])
        _move(v, on=on, type_=StockMovement.Type.SALE_RETURN, qty=1, value=item.unit_cost, source_type=source_type,
              source_id=source_id, serial=item, note=note)
        return item.unit_cost
    return receive(variant, qty=qty, unit_cost=unit_cost, on=on, type_=StockMovement.Type.SALE_RETURN,
                   source_type=source_type, source_id=source_id, note=note)
