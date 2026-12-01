"""Posting rules (in plain words on the screens):

| Event                     | Books                                                     |
|---------------------------|-----------------------------------------------------------|
| Supplier bill             | Stock up (Inventory) / You owe supplier (Payable)         |
| Pay supplier              | You owe less (Payable) / Cash or bank down                |
| Return to supplier        | You owe less / Stock down at cost; difference = loss/gain |
| Buy old phone from public | Stock up / Cash or bank down                              |
"""

from dataclasses import dataclass, field
from decimal import ROUND_DOWN, Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.capital.models import PaymentMethod
from apps.catalogue.models import ProductVariant
from apps.core.models import NumberSeries
from apps.core.templatetags.humanize_inr import format_inr
from apps.inventory import services as stock
from apps.inventory.models import SerialItem, StockMovement
from apps.ledger.models import ZERO, JournalLine
from apps.ledger.services import LedgerError, Line, balance, post_entry, reverse_entry
from apps.parties.models import Supplier

from .models import Buyback, PurchaseBill, PurchaseLine, PurchaseReturn, SupplierPayment

PAISE = Decimal("0.01")
INVENTORY, PAYABLE, STOCK_LOSS = "1200", "2010", "6100"


def _future(d):
    if d > timezone.localdate():
        raise LedgerError("Date cannot be in the future.")


def _who(user):
    return user if (user and user.pk) else None


def supplier_due(supplier: Supplier, end=None) -> Decimal:
    """What you owe this supplier: their starting due plus bills minus payments and returns."""
    qs = JournalLine.objects.filter(account__code=PAYABLE, party_type="supplier", party_id=str(supplier.pk))
    if end:
        qs = qs.filter(entry__entry_date__lte=end)
    t = qs.aggregate(dr=Sum("debit"), cr=Sum("credit"))
    return supplier.opening_due + (t["cr"] or ZERO) - (t["dr"] or ZERO)


@dataclass
class BillLine:
    variant: ProductVariant
    qty: int
    unit_price: Decimal
    serials: list = field(default_factory=list)  # list[stock.SerialIn]


def _spread_freight(lines: list[BillLine], freight: Decimal) -> list[Decimal]:
    """Landed cost per piece. Freight is shared by value; leftover paise go to the last line."""
    items_total = sum((l.unit_price * l.qty for l in lines), ZERO)
    if not freight or not items_total:
        return [Decimal(l.unit_price).quantize(PAISE) for l in lines]
    landed, used = [], ZERO
    for i, l in enumerate(lines):
        line_value = l.unit_price * l.qty
        if i == len(lines) - 1:
            share = freight - used
        else:
            share = (freight * line_value / items_total).quantize(PAISE, ROUND_DOWN)
            used += share
        landed.append(((line_value + share) / l.qty).quantize(PAISE))
    return landed


@transaction.atomic
def record_bill(*, supplier, bill_date, lines: list[BillLine], freight=ZERO, supplier_bill_no="", note="",
                paid_now: Decimal = ZERO, payment_method: PaymentMethod | None = None, user=None) -> PurchaseBill:
    _future(bill_date)
    lines = [l for l in lines if l.qty]
    if not lines:
        raise LedgerError("Add at least one item to the bill.")
    for l in lines:
        if l.unit_price < 0:
            raise LedgerError("Prices cannot be negative.")
    freight = Decimal(freight or 0).quantize(PAISE)
    bill = PurchaseBill.objects.create(
        number=NumberSeries.next("purchase", bill_date), supplier=supplier, supplier_bill_no=supplier_bill_no,
        bill_date=bill_date, freight=freight, note=note, created_by=_who(user), updated_by=_who(user),
    )
    landed = _spread_freight(lines, freight)
    stock_value = ZERO
    items_total = ZERO
    for l, unit_landed in zip(lines, landed):
        value = stock.receive(l.variant, qty=l.qty, unit_cost=unit_landed, on=bill_date, type_=StockMovement.Type.PURCHASE,
                              source_type="purchase", source_id=bill.pk, serials=l.serials)
        pl = PurchaseLine.objects.create(bill=bill, variant=l.variant, qty=l.qty, unit_price=l.unit_price,
                                         landed_unit_cost=unit_landed, line_total=(l.unit_price * l.qty).quantize(PAISE))
        if l.serials:
            pl.serials.set(SerialItem.objects.filter(source_type="purchase", source_id=str(bill.pk), variant=l.variant))
        stock_value += value
        items_total += pl.line_total
    # Landed per-piece rounding can differ from bill total by paise; the books follow the stock value.
    bill.items_total = items_total
    bill.total = stock_value
    party = {"party_type": "supplier", "party_id": str(supplier.pk)}
    bill.journal_entry = post_entry(
        entry_date=bill_date, narration=f"Purchase {bill.number} from {supplier.name}"[:255],
        lines=[Line(INVENTORY, debit=stock_value), Line(PAYABLE, credit=stock_value, **party)],
        source_type="purchase", source_id=bill.pk, user=user,
    )
    bill.save(update_fields=["items_total", "total", "journal_entry"])
    if paid_now:
        if not payment_method:
            raise LedgerError("Choose how you paid.")
        pay_supplier(supplier=supplier, paid_on=bill_date, amount=Decimal(paid_now), payment_method=payment_method, bill=bill, user=user)
    return bill


@transaction.atomic
def pay_supplier(*, supplier, paid_on, amount: Decimal, payment_method, reference="", bill=None, note="", user=None) -> SupplierPayment:
    _future(paid_on)
    amount = Decimal(amount).quantize(PAISE)
    if amount <= 0:
        raise LedgerError("Enter the amount paid.")
    available = balance(payment_method.account, end=paid_on)
    if amount > available:
        raise LedgerError(f"Only {format_inr(available)} is in {payment_method.account.name} on that date.")
    pay = SupplierPayment.objects.create(
        number=NumberSeries.next("payment", paid_on), supplier=supplier, paid_on=paid_on, amount=amount,
        payment_method=payment_method, reference=reference, bill=bill, note=note, created_by=_who(user), updated_by=_who(user),
    )
    pay.journal_entry = post_entry(
        entry_date=paid_on, narration=f"Paid {supplier.name}" + (f" for {bill.number}" if bill else ""),
        lines=[Line(PAYABLE, debit=amount, party_type="supplier", party_id=str(supplier.pk)), Line(payment_method.account, credit=amount)],
        source_type="supplier_payment", source_id=pay.pk, user=user,
    )
    pay.save(update_fields=["journal_entry"])
    return pay


@transaction.atomic
def return_to_supplier(*, supplier, returned_on, variant, qty, credit_amount: Decimal, serial: SerialItem | None = None, note="", user=None) -> PurchaseReturn:
    _future(returned_on)
    credit_amount = Decimal(credit_amount).quantize(PAISE)
    ret = PurchaseReturn.objects.create(
        number=NumberSeries.next("purchase_return", returned_on), supplier=supplier, returned_on=returned_on, variant=variant,
        qty=qty, serial=serial, credit_amount=credit_amount, note=note, created_by=_who(user), updated_by=_who(user),
    )
    cost = stock.issue(variant, qty=qty, on=returned_on, type_=StockMovement.Type.PURCHASE_RETURN, source_type="purchase_return",
                       source_id=ret.pk, serial_ids=[serial.pk] if serial else None, new_status=SerialItem.Status.RETURNED_TO_SUPPLIER)
    lines = [Line(PAYABLE, debit=credit_amount, party_type="supplier", party_id=str(supplier.pk)), Line(INVENTORY, credit=cost)]
    if credit_amount < cost:
        lines.append(Line(STOCK_LOSS, debit=cost - credit_amount, memo="Supplier gave less than cost on return"))
    elif credit_amount > cost:
        lines.append(Line(STOCK_LOSS, credit=credit_amount - cost, memo="Supplier gave more than cost on return"))
    ret.cost_value = cost
    ret.journal_entry = post_entry(entry_date=returned_on, narration=f"Returned to {supplier.name}: {variant.label}",
                                   lines=lines, source_type="purchase_return", source_id=ret.pk, user=user)
    ret.save(update_fields=["cost_value", "journal_entry"])
    return ret


@transaction.atomic
def cancel_bill(bill: PurchaseBill, *, reason: str, user=None):
    bill = PurchaseBill.objects.select_for_update().get(pk=bill.pk)
    if bill.is_cancelled:
        raise LedgerError("Already cancelled.")
    if bill.payments.filter(status=SupplierPayment.Status.POSTED).exists():
        raise LedgerError("Cancel the payments made against this bill first.")
    if not reason.strip():
        raise LedgerError("Give a reason for cancelling.")
    today = timezone.localdate()
    for line in bill.lines.all():
        stock.remove_exact(line.variant, qty=line.qty, value=(line.landed_unit_cost * line.qty).quantize(PAISE), on=today,
                           type_=StockMovement.Type.PURCHASE_CANCEL, source_type="purchase", source_id=bill.pk,
                           serial_ids=list(line.serials.values_list("pk", flat=True)))
    # The stock removed must equal what the bill added, so reverse at the bill's own value.
    reverse_entry(bill.journal_entry, reason=reason, entry_date=today, user=user)
    bill.status, bill.cancel_reason, bill.updated_by = bill.Status.CANCELLED, reason[:255], _who(user)
    bill.save(update_fields=["status", "cancel_reason", "updated_by", "updated_at"])
    return bill


@transaction.atomic
def record_buyback(*, seller, bought_on, variant, imei1, imei2="", id_type, id_number_last4, amount: Decimal, payment_method,
                   condition_notes="", id_proof=None, user=None) -> Buyback:
    _future(bought_on)
    if not variant.product.track_serial:
        raise LedgerError("Choose a phone model that tracks IMEI numbers.")
    amount = Decimal(amount).quantize(PAISE)
    available = balance(payment_method.account, end=bought_on)
    if amount > available:
        raise LedgerError(f"Only {format_inr(available)} is in {payment_method.account.name} on that date.")
    if not id_number_last4.isalnum() or len(id_number_last4) != 4:
        raise LedgerError("Enter the last 4 characters of the ID number.")
    bb = Buyback(
        number=NumberSeries.next("buyback", bought_on), bought_on=bought_on, seller=seller, id_type=id_type,
        id_number_last4=id_number_last4.upper(), variant=variant, amount=amount, payment_method=payment_method,
        condition_notes=condition_notes, created_by=_who(user), updated_by=_who(user),
    )
    if id_proof:
        bb.id_proof = id_proof
    bb.save()
    stock.receive(variant, qty=1, unit_cost=amount, on=bought_on, type_=StockMovement.Type.BUYBACK, source_type="buyback", source_id=bb.pk,
                  serials=[stock.SerialIn(imei1=imei1, imei2=imei2, condition=SerialItem.Condition.USED)])
    bb.serial = SerialItem.objects.get(source_type="buyback", source_id=str(bb.pk))
    bb.journal_entry = post_entry(entry_date=bought_on, narration=f"Bought used phone {variant.label} from {seller.name}"[:255],
                                  lines=[Line(INVENTORY, debit=amount), Line(payment_method.account, credit=amount)],
                                  source_type="buyback", source_id=bb.pk, user=user)
    bb.save(update_fields=["serial", "journal_entry"])
    return bb


@transaction.atomic
def cancel_buyback(bb: Buyback, *, reason: str, user=None):
    bb = Buyback.objects.select_for_update().get(pk=bb.pk)
    if bb.is_cancelled:
        raise LedgerError("Already cancelled.")
    today = timezone.localdate()
    stock.remove_exact(bb.variant, qty=1, value=bb.amount, on=today, type_=StockMovement.Type.BUYBACK_CANCEL,
                       source_type="buyback", source_id=bb.pk, serial_ids=[bb.serial_id])
    reverse_entry(bb.journal_entry, reason=reason, entry_date=today, user=user)
    bb.status, bb.cancel_reason, bb.updated_by = bb.Status.CANCELLED, reason[:255], _who(user)
    bb.save(update_fields=["status", "cancel_reason", "updated_by", "updated_at"])
    return bb


def suppliers_with_dues():
    return [(s, supplier_due(s)) for s in Supplier.objects.alive()]

