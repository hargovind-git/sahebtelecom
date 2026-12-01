from datetime import date
from decimal import Decimal as D

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.catalogue.models import Service
from apps.purchases import services as buy
from apps.repairs.models import RepairJob

from .factories import customer, fund, pm, supplier, variant
from .test_phase3_screens import JARGON, oc, staff_client  # noqa: F401

pytestmark = pytest.mark.django_db
DAY = date(2026, 3, 2)


@pytest.fixture
def shop():
    screen_svc = Service.objects.create(name="Screen glass replacement", default_price=D("800"))
    part = variant("Screen glass (Redmi 12)", price="300")
    buy.record_bill(supplier=supplier(), bill_date=date(2026, 3, 1), lines=[buy.BillLine(part, 5, D("150"))])
    fund("10000", method="Cash")
    return screen_svc, part


def _open_job(client, shop, **overrides):
    screen_svc, part = shop
    ravi = customer()
    data = {
        "opened_on": DAY.isoformat(),
        "customer_phone": ravi.phone,
        "customer_name": ravi.name,
        "device": "Redmi 12",
        "reported_problem": "Screen cracked",
        "estimate": "900",
        "deposit": "0",
        "l-TOTAL_FORMS": "4",
        "l-INITIAL_FORMS": "0",
    }
    data.update(overrides)
    return client.post(reverse("repairs:new"), data)


def test_owner_opens_job_and_sees_no_jargon(oc, shop):
    r = _open_job(oc, shop)
    assert r.status_code == 302, r.content[:300]
    job = RepairJob.objects.get()
    assert job.number.startswith("JOB/")
    # Check job detail page
    r = oc.get(reverse("repairs:job", args=[job.pk]))
    assert r.status_code == 200
    for word in JARGON:
        assert word not in r.content.lower(), f"Jargon found: {word}"


def test_repairs_list_accessible(oc, shop):
    _open_job(oc, shop)
    r = oc.get(reverse("repairs:list") + f"?from={DAY}&to={DAY}")
    assert r.status_code == 200
    assert b"Redmi 12" in r.content


def test_print_job_card_renders(oc, shop):
    _open_job(oc, shop)
    job = RepairJob.objects.get()
    r = oc.get(reverse("repairs:print", args=[job.pk]))
    assert r.status_code == 200
    assert b"REPAIR JOB CARD" in r.content
    assert b"Redmi 12" in r.content


def test_staff_can_open_job(staff_client, shop):
    screen_svc, _ = shop
    ravi = customer()
    r = staff_client.post(reverse("repairs:new"), {
        "opened_on": DAY.isoformat(),
        "customer_phone": ravi.phone,
        "customer_name": ravi.name,
        "device": "Samsung A14",
        "reported_problem": "Battery draining fast",
        "l-TOTAL_FORMS": "4",
        "l-INITIAL_FORMS": "0",
    })
    assert r.status_code == 302
    job = RepairJob.objects.get()
    # Detail page
    r = staff_client.get(reverse("repairs:job", args=[job.pk]))
    assert r.status_code == 200
    # Staff should not see profit
    assert b"Profit on this job" not in r.content


def test_cancel_requires_owner(staff_client, shop):
    _open_job(staff_client, shop)
    job = RepairJob.objects.get()
    r = staff_client.post(reverse("repairs:cancel", args=[job.pk]), {"reason": "test"})
    # Should redirect to login (owner_required)
    assert r.status_code in (302, 403)
    job.refresh_from_db()
    assert not job.is_cancelled
