from datetime import date
from decimal import Decimal as D

import pytest
from django.urls import reverse

from apps.expenses.models import Expense

from .factories import fund, pm
from .test_phase3_screens import JARGON, oc, staff_client  # noqa: F401

pytestmark = pytest.mark.django_db
DAY = date(2026, 3, 1)


def _post_expense(client, category="6010", amount="15000", method_name="Cash", note="March rent"):
    fund("100000", method="Cash")
    method = pm(method_name)
    return client.post(reverse("expenses:new"), {
        "expense_date": DAY.isoformat(),
        "category": category,
        "amount": amount,
        "payment_method": method.pk,
        "note": note,
    })


def test_owner_records_expense(oc):
    r = _post_expense(oc)
    assert r.status_code == 302
    exp = Expense.objects.get()
    assert exp.number.startswith("EXP/")
    assert exp.amount == D("15000")


def test_expense_list_shows_entry(oc):
    _post_expense(oc)
    r = oc.get(reverse("expenses:list") + f"?from={DAY}&to={DAY}")
    assert r.status_code == 200
    assert b"Rent" in r.content
    assert "15,000".encode() in r.content


def test_no_jargon_on_expense_pages(oc):
    _post_expense(oc)
    exp = Expense.objects.get()
    for url in (
        reverse("expenses:list"),
        reverse("expenses:new"),
    ):
        content = oc.get(url).content.lower()
        for word in JARGON:
            assert word not in content, f"Jargon {word!r} found on {url}"


def test_staff_cannot_access_expenses(staff_client):
    r = staff_client.get(reverse("expenses:list"))
    assert r.status_code in (302, 403)


def test_cancel_expense(oc):
    _post_expense(oc, amount="3000", note="Electricity")
    exp = Expense.objects.get()
    r = oc.post(reverse("expenses:cancel", args=[exp.pk]), {"reason": "Entered wrong amount"})
    assert r.status_code == 302
    exp.refresh_from_db()
    assert exp.is_cancelled
