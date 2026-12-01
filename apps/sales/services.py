"""Selling. In plain words:

- A bill records what the customer bought. Sales go up; what those items cost you
  is taken out of stock at the same moment, so profit per bill is exact.
- Money received (cash, UPI, bank, card, split any way) is saved against the bill.
  Anything unpaid becomes the customer's udhaar.
- A return gives money back (or reduces udhaar) and puts good pieces back on the shelf.
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.catalogue.models import ProductVariant, Service
from apps.core.models import NumberSeries
from apps.core.templatetags.humanize_inr import format_inr
from apps.inventory import services as stock
from apps.inventory.models import SerialItem, StockMovement
from apps.ledger.models import ZERO, JournalLine
from apps.ledger.services import LedgerError, Line, balance, post_entry, reverse_entry
from apps.parties.models import Customer

from .models import CustomerReceipt, SalesInvoice, SalesLine, SalesReturn

PAISE = Decimal("0.01")
RECEIVABLE, PRODUCT_SALES, LABOUR, OTHER_INCOME = "1100", "4010", "4020", "4090"
COGS, INVENTORY, STOCK_LOSS = "5010", "1200", "6100"


def _who(user):
    return user if (user and user.pk) else None


def _party(customer):
    return {"party_type": "customer", "party_id": str(customer.pk)} if customer else {"party_type": "walkin", "party_id": ""}


def customer_due(customer: Customer, end=None) -> Decimal:
    """Udhaar: what this customer still owes you."""
    qs = JournalLine.objects.filter(account__code=RECEIVABLE, party_type="customer", party_id=str(customer.pk))
    if end:
        qs = qs.filter(entry__entry_date__lte=end)
    t = qs.aggregate(dr=Sum("debit"), cr=Sum("credit"))
    return customer.opening_due + (t["dr"] or ZERO) - (t["cr"] or ZERO)


def invoice_due(invoice: SalesInvoice) -> Decimal:
    paid = invoice.receipts.filter(status=CustomerReceipt.Status.POSTED).aggregate(s=Sum("amount"))["s"] or ZERO
    returned = invoice_refund_credit(invoice)
    return max(invoice.total - paid - returned, ZERO)


def invoice_refund_credit(invoice: SalesInvoice) -> Decimal:
    """Returns that reduced udhaar (no cash paid back)."""
    return SalesReturn.objects.filter(line__invoice=invoice, status=SalesReturn.Status.POSTED, refund_method__isnull=True).aggregate(
        s=Sum("refund_amount"))["s"] or ZERO


@dataclass
class SaleItem:
    variant: ProductVariant | None = None
    service: Service | None = None
    qty: int = 1
    unit_price: Decimal | None = None  # None = default price
    discount: Decimal = ZERO
    imei: str = ""
    description: str = ""


def _round_rupee(amount: Decimal) -> Decimal:
    return amount.quantize(Decimal("1"), ROUND_HALF_UP)


@transaction.atomic
def create_invoice(*, invoice_date, items: list[SaleItem], payments: list[tuple] = (), customer: Customer | None = None,
                   bill_discount=ZERO, channel=SalesInvoice.Channel.COUNTER, note="", user=None, round_to_rupee=True) -> SalesInvoice:
    """payments: list of (PaymentMethod, amount, reference)."""
    if invoice_date > timezone.localdate():
        raise LedgerError("Date cannot be in the future.")
    items = [i for i in items if (i.variant or i.service) and i.qty]
    if not items:
        raise LedgerError("Add at least one item or service to the bill.")
    bill_discount = Decimal(bill_discount or 0).quantize(PAISE)
    inv = SalesInvoice.objects.create(
        number=NumberSeries.next("sales_invoice", invoice_date), invoice_date=invoice_date, customer=customer, channel=channel,
        bill_discount=bill_discount, note=note, created_by=_who(user), updated_by=_who(user),
    )
    product_income, labour_income, cost_total, items_total = ZERO, ZERO, ZERO, ZERO
    for it in items:
        if it.qty <= 0:
            raise LedgerError("Quantity must be at least 1.")
        default_price = it.variant.sale_price if it.variant else it.service.default_price
        price = Decimal(it.unit_price if it.unit_price is not None else default_price).quantize(PAISE)
        discount = Decimal(it.discount or 0).quantize(PAISE)
        if price < 0 or discount < 0:
            raise LedgerError("Prices and discounts cannot be negative.")
        line_total = price * it.qty - discount
        if line_total < 0:
            raise LedgerError("A discount cannot be more than the item's price.")
        serial, unit_cost, cost = None, ZERO, ZERO
        if it.variant:
            v = it.variant
            if v.product.track_serial:
                if it.qty != 1:
                    raise LedgerError(f"Add each piece of {v.label} on its own line with its IMEI.")
                number = (it.imei or "").strip()
                serial = SerialItem.objects.filter(variant=v, status=SerialItem.Status.IN_STOCK).filter(
                    models_q_imei(number)).first() if number else None
                if not serial:
                    raise LedgerError(f"Enter the IMEI of the {v.label} being sold (it must be in stock).")
            cost = stock.issue(v, qty=it.qty, on=invoice_date, type_=StockMovement.Type.SALE, source_type="sale", source_id=inv.pk,
                               serial_ids=[serial.pk] if serial else None)
            unit_cost = (cost / it.qty).quantize(PAISE)
            product_income += line_total
        else:
            labour_income += line_total
        description = it.description or (it.variant.label if it.variant else it.service.name)
        SalesLine.objects.create(invoice=inv, variant=it.variant, service=it.service, description=description[:200], serial=serial,
                                 qty=it.qty, unit_price=price, discount=discount, line_total=line_total, unit_cost=unit_cost, cost_total=cost)
        cost_total += cost
        items_total += line_total
    if bill_discount > items_total:
        raise LedgerError("The bill discount is more than the bill.")
    # Bill discount is shared between products and labour in proportion.
    if bill_discount:
        product_share = (bill_discount * product_income / items_total).quantize(PAISE) if items_total else ZERO
        product_income -= product_share
        labour_income -= bill_discount - product_share
    before_round = items_total - bill_discount
    total = _round_rupee(before_round) if round_to_rupee else before_round
    round_off = total - before_round
    inv.items_total, inv.round_off, inv.total, inv.cost_total = items_total, round_off, total, cost_total

    party = _party(customer)
    lines = [Line(RECEIVABLE, debit=total, **party)] if total else []
    if product_income:
        lines.append(Line(PRODUCT_SALES, credit=product_income))
    if labour_income:
        lines.append(Line(LABOUR, credit=labour_income))
    if round_off > 0:
        lines.append(Line(OTHER_INCOME, credit=round_off, memo="Round off"))
    elif round_off < 0:
        lines.append(Line(OTHER_INCOME, debit=-round_off, memo="Round off"))
    if total:
        inv.journal_entry = post_entry(entry_date=invoice_date, narration=f"Bill {inv.number}" + (f" to {customer.name}" if customer else ""),
                                       lines=lines, source_type="sales_invoice", source_id=inv.pk, user=user)
    if cost_total:
        inv.cogs_entry = post_entry(entry_date=invoice_date, narration=f"Cost of items sold on {inv.number}",
                                    lines=[Line(COGS, debit=cost_total), Line(INVENTORY, credit=cost_total)],
                                    source_type="sales_invoice", source_id=inv.pk, user=user)
    inv.save(update_fields=["items_total", "round_off", "total", "cost_total", "journal_entry", "cogs_entry"])

    paid = ZERO
    for method, amount, reference in payments:
        amount = Decimal(amount or 0).quantize(PAISE)
        if amount <= 0:
            continue
        receive_payment(customer=customer, amount=amount, payment_method=method, received_on=invoice_date, invoice=inv,
                        reference=reference, user=user, _allow_walkin=True)
        paid += amount
    if paid > total:
        raise LedgerError(f"Payments ({format_inr(paid)}) are more than the bill ({format_inr(total)}).")
    if paid < total and customer is None:
        raise LedgerError(f"{format_inr(total - paid)} is unpaid. Add the customer's name and phone to keep it as udhaar.")
    inv.paid_at_sale = paid
    inv.save(update_fields=["paid_at_sale"])
    return inv


def models_q_imei(number):
    from django.db.models import Q

    return Q(imei1=number) | Q(imei2=number) | Q(serial_no=number)


@transaction.atomic
def receive_payment(*, customer, amount: Decimal, payment_method, received_on, invoice: SalesInvoice | None = None, reference="",
                    user=None, _allow_walkin=False) -> CustomerReceipt:
    if customer is None and not _allow_walkin:
        raise LedgerError("Choose the customer.")
    if received_on > timezone.localdate():
        raise LedgerError("Date cannot be in the future.")
    amount = Decimal(amount).quantize(PAISE)
    if amount <= 0:
        raise LedgerError("Enter the amount received.")
    if invoice is None and customer is not None and amount > customer_due(customer):
        raise LedgerError(f"{customer.name} owes only {format_inr(customer_due(customer))}.")
    rc = CustomerReceipt.objects.create(
        number=NumberSeries.next("receipt", received_on), customer=customer, invoice=invoice, received_on=received_on, amount=amount,
        payment_method=payment_method, reference=reference, created_by=_who(user), updated_by=_who(user),
    )
    rc.journal_entry = post_entry(
        entry_date=received_on, narration=f"Received from {customer.name if customer else 'walk-in customer'}" + (f" for {invoice.number}" if invoice else ""),
        lines=[Line(payment_method.account, debit=amount), Line(RECEIVABLE, credit=amount, **_party(customer))],
        source_type="receipt", source_id=rc.pk, user=user,
    )
    rc.save(update_fields=["journal_entry"])
    return rc


@transaction.atomic
def return_items(*, line: SalesLine, qty: int, returned_on, refund_amount: Decimal, refund_method=None,
                 restock=SalesReturn.Restock.GOOD, reason="", user=None) -> SalesReturn:
    line = SalesLine.objects.select_for_update(of=("self",)).select_related("invoice__customer", "variant__product").get(pk=line.pk)
    inv = line.invoice
    if inv.is_cancelled:
        raise LedgerError("This bill is cancelled.")
    if qty <= 0 or qty > line.qty - line.returned_qty:
        raise LedgerError(f"Only {line.qty - line.returned_qty} of this item can still be returned.")
    refund_amount = Decimal(refund_amount).quantize(PAISE)
    if refund_amount < 0:
        raise LedgerError("Refund cannot be negative.")
    if refund_method is None and inv.customer is None:
        raise LedgerError("Walk-in customers must be paid back; choose how.")
    if refund_method is not None:
        available = balance(refund_method.account, end=returned_on)
        if refund_amount > available:
            raise LedgerError(f"Only {format_inr(available)} is in {refund_method.account.name}.")
    ret = SalesReturn.objects.create(
        number=NumberSeries.next("sales_return", returned_on), line=line, returned_on=returned_on, qty=qty, refund_amount=refund_amount,
        refund_method=refund_method, restock=restock, reason=reason, created_by=_who(user), updated_by=_who(user),
    )
    income = PRODUCT_SALES if line.variant_id else LABOUR
    pay_side = Line(refund_method.account, credit=refund_amount) if refund_method else Line(RECEIVABLE, credit=refund_amount, **_party(inv.customer))
    lines = [Line(income, debit=refund_amount), pay_side] if refund_amount else []
    cost = ZERO
    if line.variant_id:
        cost = (line.unit_cost * qty).quantize(PAISE)
        if restock == SalesReturn.Restock.GOOD and cost:
            stock.return_in(line.variant, qty=qty, unit_cost=line.unit_cost, on=returned_on, source_type="sales_return", source_id=ret.pk,
                            serial=line.serial)
            lines += [Line(INVENTORY, debit=cost), Line(COGS, credit=cost)]
        elif line.serial_id:
            SerialItem.objects.filter(pk=line.serial_id).update(status=SerialItem.Status.DAMAGED)
        # Damaged: the cost was already counted when sold, so the loss is already in profit.
    if lines:
        ret.journal_entry = post_entry(entry_date=returned_on, narration=f"Return on {inv.number}: {line.description}"[:255], lines=lines,
                                       source_type="sales_return", source_id=ret.pk, user=user)
    ret.cost_value = cost
    ret.save(update_fields=["journal_entry", "cost_value"])
    line.returned_qty += qty
    line.save(update_fields=["returned_qty"])
    return ret


@transaction.atomic
def cancel_invoice(inv: SalesInvoice, *, reason: str, user=None) -> SalesInvoice:
    """For a bill made by mistake: everything goes back (stock, money, udhaar)."""
    inv = SalesInvoice.objects.select_for_update().get(pk=inv.pk)
    if inv.is_cancelled:
        raise LedgerError("Already cancelled.")
    if not reason.strip():
        raise LedgerError("Give a reason for cancelling.")
    if SalesReturn.objects.filter(line__invoice=inv).exists():
        raise LedgerError("Some items on this bill were already returned; use returns for the rest.")
    today = timezone.localdate()
    for rc in inv.receipts.filter(status=CustomerReceipt.Status.POSTED):
        reverse_entry(rc.journal_entry, reason=f"Bill {inv.number} cancelled", entry_date=today, user=user)
        rc.status, rc.cancel_reason = rc.Status.CANCELLED, f"Bill {inv.number} cancelled"
        rc.save(update_fields=["status", "cancel_reason"])
    for line in inv.lines.select_related("variant"):
        if line.variant_id and line.cost_total:
            stock.return_in(line.variant, qty=line.qty, unit_cost=line.unit_cost, on=today, source_type="sale_cancel",
                            source_id=inv.pk, serial=line.serial)
    if inv.journal_entry_id:
        reverse_entry(inv.journal_entry, reason=reason, entry_date=today, user=user)
    if inv.cogs_entry_id:
        reverse_entry(inv.cogs_entry, reason=reason, entry_date=today, user=user)
    inv.status, inv.cancel_reason, inv.updated_by = inv.Status.CANCELLED, reason[:255], _who(user)
    inv.save(update_fields=["status", "cancel_reason", "updated_by", "updated_at"])
    return inv


def sales_summary(start, end) -> dict:
    qs = SalesInvoice.objects.filter(status=SalesInvoice.Status.POSTED, invoice_date__gte=start, invoice_date__lte=end)
    agg = qs.aggregate(total=Sum("total"), cost=Sum("cost_total"))
    total, cost = agg["total"] or ZERO, agg["cost"] or ZERO
    return {"count": qs.count(), "total": total, "cost": cost, "profit": total - cost}
