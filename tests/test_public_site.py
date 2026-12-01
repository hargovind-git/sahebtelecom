"""Public website screen tests (no login required)."""
import pytest
from django.test import Client
from django.urls import reverse

from apps.catalogue.models import Category, Service
from apps.core.models import BusinessSettings

pytestmark = pytest.mark.django_db

JARGON = (b"debit", b"credit note", b"ledger", b"journal", b"equity", b"payable", b"receivable", b"cogs")


@pytest.fixture
def anon():
    return Client()


@pytest.fixture(autouse=True)
def biz():
    BusinessSettings.objects.update_or_create(
        pk=1,
        defaults={
            "trade_name": "Saheb Telecom",
            "address": "Shop 5, Main Market, Muzaffarnagar",
            "phone": "9876543210",
            "whatsapp": "919876543210",
            "email": "info@sahebtelecom.in",
        },
    )


def test_home_loads(anon):
    r = anon.get("/")
    assert r.status_code == 200
    assert b"Saheb Telecom" in r.content


def test_home_has_whatsapp_link(anon):
    r = anon.get("/")
    assert b"wa.me" in r.content


def test_services_page_loads(anon):
    r = anon.get("/services/")
    assert r.status_code == 200
    assert b"Repair" in r.content


def test_services_page_lists_services(anon):
    Service.objects.create(name="Screen Replacement", default_price=1500, warranty_days=30)
    r = anon.get("/services/")
    assert r.status_code == 200
    assert b"Screen Replacement" in r.content
    assert b"1,500" in r.content or b"1500" in r.content


def test_contact_page_loads(anon):
    r = anon.get("/contact/")
    assert r.status_code == 200
    assert b"Muzaffarnagar" in r.content


def test_contact_shows_phone(anon):
    r = anon.get("/contact/")
    assert b"9876543210" in r.content


def test_home_shows_service_previews(anon):
    Service.objects.create(name="Battery Replacement", default_price=500)
    r = anon.get("/")
    assert b"Battery Replacement" in r.content


def test_no_jargon_on_public_pages(anon):
    for path in ("/", "/services/", "/contact/"):
        content = anon.get(path).content.lower()
        for word in JARGON:
            assert word not in content, f"Jargon {word!r} found on {path}"


def test_public_pages_no_login_required(anon):
    for path in ("/", "/services/", "/contact/"):
        r = anon.get(path)
        assert r.status_code == 200, f"{path} returned {r.status_code}"


def test_erp_link_absent_for_anonymous(anon):
    for path in ("/", "/services/", "/contact/"):
        r = anon.get(path)
        assert b"/erp/admin" not in r.content
