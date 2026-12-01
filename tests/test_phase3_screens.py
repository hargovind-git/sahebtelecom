from datetime import date
from decimal import Decimal as D

import pytest
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.urls import reverse
from django_otp import DEVICE_ID_SESSION_KEY
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.catalogue.models import ProductVariant
from apps.inventory.models import SerialItem
from apps.purchases.models import Buyback, PurchaseBill

from .factories import fund, pm, supplier, variant

pytestmark = pytest.mark.django_db
JARGON = (b"debit", b"credit note", b"ledger", b"journal", b"equity", b"payable", b"receivable", b"cogs")


def login(client, user):
    TOTPDevice.objects.create(user=user, name="phone", confirmed=True)
    client.force_login(user)
    s = client.session
    s[DEVICE_ID_SESSION_KEY] = TOTPDevice.objects.get(user=user).persistent_id
    s.save()
    return client


@pytest.fixture
def oc(client, owner):
    return login(client, owner)


@pytest.fixture
def staff_client(client, django_user_model):
    call_command("setup_roles", verbosity=0)
    u = django_user_model.objects.create_user("helper", password="x-long-Password-1")
    u.groups.add(Group.objects.get(name="Staff"))
    return login(client, u)


def test_add_item_bill_and_see_stock(oc):
    r = oc.post(reverse("inventory:product_new"), {"name": "Type-C cable", "new_category": "Cables", "variant_name": "Standard",
                                                   "sale_price": "199", "reorder_level": "3"})
    assert r.status_code == 302
    v = ProductVariant.objects.get(product__name="Type-C cable")
    s = supplier()
    data = {"supplier": s.pk, "bill_date": "2026-03-01", "freight": "20", "l-TOTAL_FORMS": "6", "l-INITIAL_FORMS": "0",
            "l-0-variant": v.pk, "l-0-qty": "10", "l-0-unit_price": "60"}
    r = oc.post(reverse("purchases:bill_new"), data)
    assert r.status_code == 302, r.content.decode()[:2000]
    v.refresh_from_db()
    assert v.qty_on_hand == 10 and v.avg_cost == D("62.00")
    page = oc.get(reverse("inventory:list"))
    assert b"Type-C cable" in page.content and "₹620".encode() in page.content
    for url in (reverse("inventory:list"), reverse("purchases:overview"), reverse("purchases:supplier", args=[s.pk]),
                reverse("purchases:bill", args=[PurchaseBill.objects.get().pk]), reverse("inventory:item", args=[v.pk])):
        content = oc.get(url).content.lower()
        for word in JARGON:
            assert word not in content, (url, word)


def test_bill_screen_shows_imei_problem_in_plain_words(oc):
    phone = variant("Redmi 13", serial=True)
    s = supplier()
    data = {"supplier": s.pk, "bill_date": "2026-03-01", "l-TOTAL_FORMS": "6", "l-INITIAL_FORMS": "0",
            "l-0-variant": phone.pk, "l-0-qty": "2", "l-0-unit_price": "9000", "l-0-imeis": "356789012345671"}
    r = oc.post(reverse("purchases:bill_new"), data)
    assert r.status_code == 200 and b"needs one IMEI or serial number per piece" in r.content
    assert PurchaseBill.objects.count() == 0


def test_buyback_screen(oc, tmp_path, settings):
    settings.MEDIA_ROOT = tmp_path
    fund("50000", method="Cash")
    phone = variant("Samsung A14 (used)", serial=True)
    from django.core.files.uploadedfile import SimpleUploadedFile

    r = oc.post(reverse("purchases:buyback"), {
        "bought_on": "2026-03-01", "seller_name": "Ravi", "seller_phone": "9876543210", "id_type": "aadhaar", "id_number_last4": "4321",
        "variant": phone.pk, "imei1": "356789012345671", "amount": "4500", "payment_method": pm("Cash").pk,
        "id_proof": SimpleUploadedFile("id.jpg", b"\xff\xd8\xff fake", content_type="image/jpeg"),
    })
    assert r.status_code == 302, r.content.decode()[:1500]
    bb = Buyback.objects.get()
    assert bb.serial.condition == "used" and bb.id_number_last4 == "4321"
    assert bb.id_proof.name.startswith("private/id-proofs/")
    assert oc.get(reverse("purchases:buyback_id", args=[bb.pk])).status_code == 200


def test_staff_sees_stock_without_costs_and_cannot_open_buying(staff_client):
    v = variant("Earphones")
    from apps.purchases import services as buy

    buy.record_bill(supplier=supplier(), bill_date=date(2026, 3, 1), lines=[buy.BillLine(v, 5, D("123"))])
    page = staff_client.get(reverse("inventory:list"))
    assert page.status_code == 200 and b"Earphones" in page.content
    assert b"Cost each" not in page.content and "₹615".encode() not in page.content
    assert staff_client.get(reverse("purchases:overview")).status_code == 403
    assert staff_client.get(reverse("purchases:bill_new")).status_code == 403
    assert staff_client.get(reverse("inventory:adjust")).status_code == 403
    assert staff_client.get(reverse("purchases:buyback")).status_code == 200
