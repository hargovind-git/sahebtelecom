"""Repair jobs. In plain words:

- A job card records a device brought in for repair. You note the problem, give
  the customer a quoted price, and optionally collect a deposit up front.
- As work is done, you add services (labour) and parts used. Each part is taken
  out of stock the moment it is added.
- When the job is finished you mark it Ready, then collect the remaining balance
  and mark it Delivered. The full amount hits your income at that point.
- Cancelling a job refunds the deposit, puts parts back on the shelf, and
  reverses everything in your books.
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone

from apps.catalogue.models import ProductVariant, Service
from apps.core.models import NumberSeries
from apps.inventory import services as stock
from apps.inventory.models import SerialItem, StockMovement
from apps.ledger.models import ZERO
from apps.ledger.services import LedgerError, Line, balance, post_entry, reverse_entry
from apps.parties.models import Customer

from .models import RepairJob, RepairLine, RepairReceipt

PAISE = Decimal("0.01")

# Account codes
REPAIR_LABOUR = "4020"   # Service labour income
REPAIR_PARTS = "4030"    # Parts-used income
COGS_REPAIR = "5020"     # Cost of parts used in repairs
INVENTORY = "1200"
ADVANCES = "2100"        # Customer deposits / advances


def _who(user):
    return user if (user and user.pk) else None


def job_balance_due(job: RepairJob) -> Decimal:
    """What the customer still owes: total minus deposit minus any extra receipts."""
    from django.db.models import Sum
    if job.job_status == RepairJob.JobStatus.DELIVERED:
        return ZERO
    receipts_paid = job.receipts.filter(status=RepairReceipt.Status.POSTED).aggregate(s=Sum("amount"))["s"] or ZERO
    return max(job.total - job.deposit - receipts_paid, ZERO)


@dataclass
class JobItem:
    service: Service | None = None
    variant: ProductVariant | None = None
    qty: int = 1
    unit_price: Decimal | None = None


@transaction.atomic
def create_job(*, opened_on, customer: Customer, device: str, reported_problem: str,
               estimate=ZERO, deposit=ZERO, deposit_method=None, promised_by=None,
               assigned_to=None, imei="", user=None) -> RepairJob:
    if opened_on > timezone.localdate():
        raise LedgerError("Date cannot be in the future.")
    if not device.strip():
        raise LedgerError("Enter the device name, e.g. Redmi Note 12.")
    if not reported_problem.strip():
        raise LedgerError("Describe the problem the customer reported.")
    estimate = Decimal(estimate or 0).quantize(PAISE)
    deposit = Decimal(deposit or 0).quantize(PAISE)
    if estimate < 0 or deposit < 0:
        raise LedgerError("Amounts cannot be negative.")
    if deposit > estimate and estimate > 0:
        raise LedgerError("Deposit cannot be more than the quoted price.")
    job = RepairJob.objects.create(
        number=NumberSeries.next("repair_job", opened_on),
        opened_on=opened_on, promised_by=promised_by, customer=customer,
        device=device.strip(), imei=(imei or "").strip(), reported_problem=reported_problem.strip(),
        estimate=estimate, deposit=deposit, deposit_method=deposit_method,
        assigned_to=assigned_to, created_by=_who(user), updated_by=_who(user),
    )
    if deposit and deposit_method:
        job.deposit_entry = post_entry(
            entry_date=opened_on,
            narration=f"Deposit for {job.number} – {customer.name}",
            lines=[
                Line(deposit_method.account, debit=deposit),
                Line(ADVANCES, credit=deposit, party_type="customer", party_id=str(customer.pk)),
            ],
            source_type="repair_job", source_id=job.pk, user=user,
        )
        job.save(update_fields=["deposit_entry"])
    return job


@transaction.atomic
def add_line(*, job: RepairJob, service: Service | None = None, variant: ProductVariant | None = None,
             qty: int = 1, unit_price: Decimal | None = None, user=None) -> RepairLine:
    if job.is_cancelled:
        raise LedgerError("This job is cancelled.")
    if job.job_status == RepairJob.JobStatus.DELIVERED:
        raise LedgerError("This job is already delivered.")
    if not service and not variant:
        raise LedgerError("Choose a service or a part.")
    if qty <= 0:
        raise LedgerError("Quantity must be at least 1.")
    work_date = job.opened_on  # post on the job's date so COGS matches income date

    default_price = variant.sale_price if variant else service.default_price
    price = Decimal(unit_price if unit_price is not None else default_price).quantize(PAISE)
    if price < 0:
        raise LedgerError("Price cannot be negative.")
    line_total = (price * qty).quantize(PAISE)

    unit_cost, cost = ZERO, ZERO
    if variant:
        cost = stock.issue(variant, qty=qty, on=work_date, type_=StockMovement.Type.REPAIR_USE,
                           source_type="repair_job", source_id=job.pk)
        unit_cost = (cost / qty).quantize(PAISE)

    description = variant.label if variant else service.name
    line = RepairLine.objects.create(
        job=job, service=service, variant=variant, description=description[:200],
        qty=qty, unit_price=price, unit_cost=unit_cost, line_total=line_total, cost_total=cost,
    )
    if cost:
        # Keep books (inventory account 1200) in sync with the item list immediately.
        post_entry(
            entry_date=work_date,
            narration=f"Parts used in {job.number}: {description[:100]}",
            lines=[Line(COGS_REPAIR, debit=cost), Line(INVENTORY, credit=cost)],
            source_type="repair_line", source_id=line.pk, user=user,
        )
    _recalculate_job(job)
    return line


def _recalculate_job(job: RepairJob):
    from django.db.models import Q, Sum
    agg = job.lines.aggregate(
        labour=Sum("line_total", filter=Q(variant__isnull=True)),
        parts=Sum("line_total", filter=Q(variant__isnull=False)),
        cost=Sum("cost_total"),
    )
    job.labour_total = agg["labour"] or ZERO
    job.parts_total = agg["parts"] or ZERO
    job.cost_total = agg["cost"] or ZERO
    job.total = job.labour_total + job.parts_total
    job.save(update_fields=["labour_total", "parts_total", "total", "cost_total", "updated_at"])


@transaction.atomic
def remove_line(*, line: RepairLine, user=None):
    job = line.job
    if job.is_cancelled or job.job_status == RepairJob.JobStatus.DELIVERED:
        raise LedgerError("Cannot remove a line from a cancelled or delivered job.")
    today = job.opened_on  # reverse on the job's date to keep books clean
    if line.variant_id and line.cost_total:
        stock.return_in(line.variant, qty=line.qty, unit_cost=line.unit_cost, on=today,
                        source_type="repair_line_del", source_id=line.pk)
        from apps.ledger.models import JournalEntry
        cogs_entry = JournalEntry.objects.filter(source_type="repair_line", source_id=str(line.pk)).first()
        if cogs_entry:
            reverse_entry(cogs_entry, reason=f"Line removed from {job.number}", entry_date=today, user=user)
    line.delete()
    _recalculate_job(job)


@transaction.atomic
def update_job_status(job: RepairJob, new_status: str, *, user=None) -> RepairJob:
    job = RepairJob.objects.select_for_update().get(pk=job.pk)
    if job.is_cancelled:
        raise LedgerError("This job is cancelled.")
    allowed = {
        RepairJob.JobStatus.WAITING: [RepairJob.JobStatus.IN_PROGRESS.value],
        RepairJob.JobStatus.IN_PROGRESS: [RepairJob.JobStatus.READY.value, RepairJob.JobStatus.WAITING.value],
        RepairJob.JobStatus.READY: [RepairJob.JobStatus.IN_PROGRESS.value],
    }
    valid_values = [s.value for s in RepairJob.JobStatus if s != RepairJob.JobStatus.CANCELLED]
    if new_status not in valid_values:
        raise LedgerError("Invalid status.")
    if new_status == RepairJob.JobStatus.DELIVERED.value:
        raise LedgerError("Use deliver_job() to mark a job delivered and collect the balance.")
    if new_status not in allowed.get(job.job_status, []):
        raise LedgerError(f"Cannot move a {job.get_job_status_display()} job to that status.")
    job.job_status = new_status
    job.updated_by = _who(user)
    job.save(update_fields=["job_status", "updated_by", "updated_at"])
    return job


@transaction.atomic
def deliver_job(job: RepairJob, *, payment_method=None, payment_reference="", delivered_on=None, user=None) -> RepairJob:
    """Mark job delivered: post income, deduct deposit from advance account, collect balance."""
    job = RepairJob.objects.select_for_update().get(pk=job.pk)
    if job.is_cancelled:
        raise LedgerError("This job is cancelled.")
    if job.job_status == RepairJob.JobStatus.DELIVERED:
        raise LedgerError("Already delivered.")
    if job.job_status not in (RepairJob.JobStatus.IN_PROGRESS, RepairJob.JobStatus.READY):
        raise LedgerError("Mark the job Ready before delivering it.")
    today = delivered_on or timezone.localdate()
    if today > timezone.localdate():
        raise LedgerError("Date cannot be in the future.")
    balance_due = max(job.total - job.deposit, ZERO)
    if balance_due > 0 and not payment_method:
        raise LedgerError(f"₹{balance_due:,.2f} is still due. Choose how the customer will pay.")
    if balance_due > 0 and payment_method:
        avail = balance(payment_method.account, end=today)
        # We just need a valid method; balance check is not needed here as money comes in.
    # Build the income journal lines
    lines = []
    if job.labour_total:
        lines.append(Line(REPAIR_LABOUR, credit=job.labour_total))
    if job.parts_total:
        lines.append(Line(REPAIR_PARTS, credit=job.parts_total))
    # Offset: advance absorbed + balance received
    if job.deposit:
        lines.append(Line(ADVANCES, debit=job.deposit, party_type="customer", party_id=str(job.customer_id)))
    if balance_due and payment_method:
        lines.append(Line(payment_method.account, debit=balance_due))
    elif job.total == ZERO:
        pass  # free job, nothing to post
    if lines:
        job.journal_entry = post_entry(
            entry_date=today,
            narration=f"Repair income {job.number} – {job.customer.name}",
            lines=lines,
            source_type="repair_job", source_id=job.pk, user=user,
        )
    # COGS already posted per-line in add_line; no additional entry needed here.
    job.job_status = RepairJob.JobStatus.DELIVERED
    job.delivered_on = today
    job.updated_by = _who(user)
    job.save(update_fields=["job_status", "delivered_on", "journal_entry", "updated_by", "updated_at"])
    return job


@transaction.atomic
def cancel_job(job: RepairJob, *, reason: str, user=None) -> RepairJob:
    job = RepairJob.objects.select_for_update().get(pk=job.pk)
    if job.is_cancelled:
        raise LedgerError("Already cancelled.")
    if job.job_status == RepairJob.JobStatus.DELIVERED:
        raise LedgerError("A delivered job cannot be cancelled.")
    if not reason.strip():
        raise LedgerError("Give a reason for cancelling.")
    today = timezone.localdate()
    # Put parts back on the shelf and reverse their per-line COGS entries
    from apps.ledger.models import JournalEntry
    for line in job.lines.select_related("variant"):
        if line.variant_id and line.cost_total:
            stock.return_in(line.variant, qty=line.qty, unit_cost=line.unit_cost, on=today,
                            source_type="repair_job_cancel", source_id=job.pk)
            # Reverse the COGS entry that was posted when this line was added
            cogs_entry = JournalEntry.objects.filter(
                source_type="repair_line", source_id=str(line.pk)
            ).first()
            if cogs_entry:
                reverse_entry(cogs_entry, reason=f"{job.number} cancelled", entry_date=today, user=user)
    # Reverse deposit entry if any
    if job.deposit_entry_id:
        reverse_entry(job.deposit_entry, reason=f"{job.number} cancelled", entry_date=today, user=user)
    job.status = RepairJob.Status.CANCELLED
    job.job_status = RepairJob.JobStatus.CANCELLED
    job.cancel_reason = reason[:255]
    job.updated_by = _who(user)
    job.save(update_fields=["status", "job_status", "cancel_reason", "updated_by", "updated_at"])
    return job


def repairs_summary(start, end) -> dict:
    from django.db.models import Sum
    qs = RepairJob.objects.filter(
        job_status=RepairJob.JobStatus.DELIVERED,
        delivered_on__gte=start, delivered_on__lte=end,
    )
    agg = qs.aggregate(total=Sum("total"), cost=Sum("cost_total"))
    total, cost = agg["total"] or ZERO, agg["cost"] or ZERO
    return {"count": qs.count(), "total": total, "cost": cost, "profit": total - cost}
