from decimal import Decimal as D

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.catalogue.models import Service
from apps.purchases import services as buy
from apps.sales.models import SalesInvoice

from .factories import pm, supplier, variant
from .test_phase3_screens import JARGON, oc, staff_client  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def cable():
    v = variant("Cable", price="199")
    buy.record_bill(supplier=supplier(), bill_date=timezone.localdate(), lines=[buy.BillLine(v, 10, D("80"))])
    return v


def _bill(client, cable, **extra):
    data = {"invoice_date": timezone.localdate().isoformat(), "r-TOTAL_FORMS": "6", "r-INITIAL_FORMS": "0",
            "r-0-variant": cable.pk, "r-0-qty": "2", f"pay_{pm('Cash').pk}": "398"}
    data.update(extra)
    return client.post(reverse("sales:new"), data)


def test_owner_bills_prints_and_sees_profit(oc, cable):
    r = _bill(oc, cable)
    assert r.status_code == 302, r.content.decode()[:3000]
    inv = SalesInvoice.objects.get()
    assert inv.total == D("398.00") and inv.cost_total == D("160.00")
    page = oc.get(reverse("sales:invoice", args=[inv.pk])).content
    assert b"Your cost" in page and b"Profit on this bill" in page
    printed = oc.get(reverse("sales:print", args=[inv.pk])).content
    assert b"INVOICE" in printed and b"TAX INVOICE" not in printed and inv.number.encode() in printed
    home = oc.get(reverse("core:dashboard")).content
    assert b"Billed today" in home and "₹398".encode() in home
    for url in (reverse("sales:list"), reverse("sales:new"), reverse("sales:invoice", args=[inv.pk]), reverse("sales:customers")):
        content = oc.get(url).content.lower()
        for word in JARGON:
            assert word not in content, (url, word)


def test_udhaar_bill_creates_customer(oc, cable):
    r = _bill(oc, cable, **{f"pay_{pm('Cash').pk}": "100", "customer_phone": "9000000001", "customer_name": "Sohail"})
    assert r.status_code == 302
    inv = SalesInvoice.objects.get()
    assert inv.customer.name == "Sohail"
    page = oc.get(reverse("sales:customer", args=[inv.customer.pk])).content
    assert "₹298".encode() in page


def test_walk_in_must_pay_in_full(oc, cable):
    r = _bill(oc, cable, **{f"pay_{pm('Cash').pk}": "100"})
    assert r.status_code == 200 and not SalesInvoice.objects.exists()


def test_staff_can_bill_but_not_see_cost_or_cancel(staff_client, cable):
    r = _bill(staff_client, cable)
    assert r.status_code == 302
    inv = SalesInvoice.objects.get()
    page = staff_client.get(reverse("sales:invoice", args=[inv.pk])).content
    assert b"Your cost" not in page and b"Profit" not in page
    assert b"Profit" not in staff_client.get(reverse("sales:list")).content
    assert b"Profit" not in staff_client.get(reverse("core:dashboard")).content
    r = staff_client.post(reverse("sales:cancel", args=[inv.pk]), {"reason": "test"})
    assert r.status_code in (302, 403)
    inv.refresh_from_db()
    assert not inv.is_cancelled


def test_service_only_bill(oc):
    s = Service.objects.create(name="Screen guard fitting", default_price=D("50"))
    data = {"invoice_date": timezone.localdate().isoformat(), "r-TOTAL_FORMS": "6", "r-INITIAL_FORMS": "0",
            "r-0-service": s.pk, f"pay_{pm('UPI').pk}": "50"}
    assert oc.post(reverse("sales:new"), data).status_code == 302
    assert SalesInvoice.objects.get().total == D("50.00")
