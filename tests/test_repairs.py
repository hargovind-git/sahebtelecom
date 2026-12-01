from datetime import date
from decimal import Decimal as D

import pytest

from apps.catalogue.models import Service
from apps.inventory import services as stock
from apps.inventory.models import SerialItem
from apps.ledger.services import LedgerError, balance, income_statement
from apps.purchases import services as buy
from apps.repairs import services as repair
from apps.repairs.models import RepairJob

from .factories import customer, fund, pm, supplier, variant

pytestmark = pytest.mark.django_db
DAY = date(2026, 3, 2)


@pytest.fixture
def shop():
    screen_glass = Service.objects.create(name="Screen glass replacement", default_price=D("800"))
    battery = Service.objects.create(name="Battery replacement", default_price=D("500"))
    part = variant("Screen glass (Redmi 12)", price="300")
    buy.record_bill(supplier=supplier(), bill_date=date(2026, 3, 1), lines=[buy.BillLine(part, 5, D("150"))])
    fund("10000", method="Cash")
    return screen_glass, battery, part


def test_job_opened_with_deposit(shop, flush_constraints):
    screen_glass, _, _ = shop
    ravi = customer()
    job = repair.create_job(opened_on=DAY, customer=ravi, device="Redmi 12", reported_problem="Screen cracked",
                            estimate=D("900"), deposit=D("200"), deposit_method=pm("Cash"))
    flush_constraints()
    assert job.number.startswith("JOB/")
    assert job.job_status == "waiting"
    assert job.deposit == D("200.00")
    # Deposit posted: advances account holds ₹200, cash went up by ₹200
    assert balance("2100") == D("200.00")
    assert balance("1010") == D("10200.00")  # fund 10000 + deposit received 200


def test_add_service_line(shop, flush_constraints):
    screen_glass, _, _ = shop
    ravi = customer()
    job = repair.create_job(opened_on=DAY, customer=ravi, device="Redmi 12", reported_problem="Screen cracked")
    repair.add_line(job=job, service=screen_glass)
    flush_constraints()
    job.refresh_from_db()
    assert job.total == D("800.00")
    assert job.labour_total == D("800.00")
    assert job.cost_total == D("0.00")


def test_add_part_takes_stock(shop, flush_constraints):
    _, _, part = shop
    ravi = customer()
    job = repair.create_job(opened_on=DAY, customer=ravi, device="Redmi 12", reported_problem="Broken screen")
    repair.add_line(job=job, variant=part, qty=1)
    flush_constraints()
    job.refresh_from_db()
    part.refresh_from_db()
    assert part.qty_on_hand == 4
    assert job.parts_total == D("300.00")
    assert job.cost_total == D("150.00")
    assert stock.stock_check()["difference"] == 0


def test_deliver_job_posts_income(shop, flush_constraints):
    screen_glass, _, part = shop
    ravi = customer()
    job = repair.create_job(opened_on=DAY, customer=ravi, device="Redmi 12", reported_problem="Screen cracked",
                            estimate=D("1100"), deposit=D("200"), deposit_method=pm("Cash"))
    repair.add_line(job=job, service=screen_glass)
    repair.add_line(job=job, variant=part)
    repair.update_job_status(job, "in_progress")
    repair.update_job_status(job, "ready")
    repair.deliver_job(job, payment_method=pm("Cash"), delivered_on=DAY)
    flush_constraints()
    job.refresh_from_db()
    assert job.job_status == "delivered"
    assert job.total == D("1100.00")
    assert job.balance_due == D("0.00")
    pl = income_statement(start=DAY, end=DAY)
    assert pl["revenue"] == D("1100.00")
    assert pl["cogs"] == D("150.00")
    assert stock.stock_check()["difference"] == 0


def test_cancel_job_restores_stock_and_deposit(shop, flush_constraints):
    _, _, part = shop
    ravi = customer()
    job = repair.create_job(opened_on=DAY, customer=ravi, device="Redmi 12", reported_problem="Screen broken",
                            deposit=D("100"), deposit_method=pm("Cash"))
    repair.add_line(job=job, variant=part)
    repair.cancel_job(job, reason="Customer changed mind")
    flush_constraints()
    part.refresh_from_db()
    assert part.qty_on_hand == 5
    assert balance("2100") == D("0.00")
    assert income_statement(start=date(2026, 1, 1), end=date(2026, 12, 31))["net_profit"] == D("0.00")
    assert stock.stock_check()["difference"] == 0


def test_delivered_job_cannot_be_cancelled(shop):
    screen_glass, _, _ = shop
    ravi = customer()
    job = repair.create_job(opened_on=DAY, customer=ravi, device="Redmi 12", reported_problem="Screen cracked",
                            estimate=D("800"))
    repair.add_line(job=job, service=screen_glass)
    repair.update_job_status(job, "in_progress")
    repair.update_job_status(job, "ready")
    repair.deliver_job(job, payment_method=pm("Cash"), delivered_on=DAY)
    with pytest.raises(LedgerError, match="delivered"):
        repair.cancel_job(job, reason="late cancel")


def test_status_transitions_enforced(shop):
    screen_glass, _, _ = shop
    ravi = customer()
    job = repair.create_job(opened_on=DAY, customer=ravi, device="Phone", reported_problem="Dead")
    with pytest.raises(LedgerError):
        repair.update_job_status(job, "ready")  # can't skip in_progress
    repair.update_job_status(job, "in_progress")
    with pytest.raises(LedgerError):
        repair.update_job_status(job, "delivered")  # must use deliver_job
    repair.update_job_status(job, "ready")
    with pytest.raises(LedgerError):
        repair.update_job_status(job, "waiting")  # can't go back from ready to waiting


def test_remove_line_puts_part_back(shop, flush_constraints):
    _, _, part = shop
    ravi = customer()
    job = repair.create_job(opened_on=DAY, customer=ravi, device="Redmi 12", reported_problem="Screen broken")
    line = repair.add_line(job=job, variant=part, qty=2)
    repair.remove_line(line=line)
    flush_constraints()
    part.refresh_from_db()
    assert part.qty_on_hand == 5
    job.refresh_from_db()
    assert job.total == D("0.00")
    assert stock.stock_check()["difference"] == 0
