from datetime import date
from decimal import Decimal

import pytest
from django.db import DatabaseError, connection, transaction

from apps.ledger.models import JournalEntry, JournalLine, PeriodLock
from apps.ledger.services import LedgerError, Line, balance, post_entry, reverse_entry

pytestmark = pytest.mark.django_db
D = date(2026, 12, 1)


def capital(amount="200000.00", on=D):
    return post_entry(entry_date=on, narration="Owner capital", lines=[Line("1020", debit=amount), Line("3010", credit=amount)])


def test_balanced_entry_posts_and_numbers_by_financial_year(flush_constraints):
    e = capital()
    flush_constraints()
    assert e.number == "JV/26-27/00001"
    assert capital(on=date(2027, 4, 1)).number == "JV/27-28/00001"
    assert balance("1020") == Decimal("400000.00")
    assert balance("3010") == Decimal("400000.00")


@pytest.mark.parametrize(
    "lines, message",
    [
        ([Line("1020", debit="100"), Line("3010", credit="90")], "does not balance"),
        ([Line("1020", debit="100")], "at least two lines"),
        ([Line("1020", debit="100", credit="100"), Line("3010", credit="0")], "either a debit or a credit"),
        ([Line("1020", debit=100.5), Line("3010", credit=100.5)], "never float"),
        ([Line("1020", debit="1.005"), Line("3010", credit="1.005")], "2 decimal places"),
        ([Line("9999", debit="1"), Line("3010", credit="1")], "Unknown account"),
        ([Line("1300", debit="1"), Line("3010", credit="1")], "inactive"),
    ],
)
def test_invalid_entries_are_rejected(lines, message):
    with pytest.raises(LedgerError, match=message):
        post_entry(entry_date=D, narration="bad", lines=lines)
    assert JournalEntry.objects.count() == 0


def test_period_lock_blocks_python_and_database():
    lock = PeriodLock.load()
    lock.locked_until = date(2026, 11, 30)
    lock.save()
    with pytest.raises(LedgerError, match="locked"):
        capital(on=date(2026, 11, 30))
    # Even a raw insert that bypasses the service is refused by PostgreSQL.
    with pytest.raises(DatabaseError, match="locked"), transaction.atomic():
        JournalEntry.objects.create(number="X1", entry_date=date(2026, 11, 1), narration="sneaky")
    capital(on=date(2026, 12, 1))  # after the lock is fine


def test_posted_entries_cannot_be_edited_or_deleted(flush_constraints):
    e = capital()
    flush_constraints()
    line = e.lines.first()
    with pytest.raises(DatabaseError, match="cannot be changed"), transaction.atomic():
        JournalLine.objects.filter(pk=line.pk).update(debit=Decimal("1.00"))
    with pytest.raises(DatabaseError, match="cannot be edited"), transaction.atomic():
        JournalEntry.objects.filter(pk=e.pk).update(narration="changed")
    with pytest.raises(DatabaseError, match="cannot be changed or deleted"), transaction.atomic(), connection.cursor() as cur:
        cur.execute("DELETE FROM ledger_journalline WHERE entry_id = %s", [e.pk])
    with pytest.raises(DatabaseError, match="cannot be deleted"), transaction.atomic(), connection.cursor() as cur:
        cur.execute("DELETE FROM ledger_journalentry WHERE id = %s", [e.pk])
    with pytest.raises(PermissionError):
        e.delete()


def test_database_refuses_unbalanced_entry_written_directly(flush_constraints):
    from apps.ledger.models import Account

    with pytest.raises(DatabaseError, match="not valid"), transaction.atomic():
        e = JournalEntry.objects.create(number="RAW1", entry_date=D, narration="raw")
        JournalLine.objects.create(entry=e, account=Account.objects.get(code="1020"), debit=Decimal("10"))
        JournalLine.objects.create(entry=e, account=Account.objects.get(code="3010"), credit=Decimal("9"))
        flush_constraints()


def test_marking_reversed_without_a_reversal_is_refused(flush_constraints):
    e = capital()
    flush_constraints()
    with pytest.raises(DatabaseError, match="only after its reversal"), transaction.atomic():
        JournalEntry.objects.filter(pk=e.pk).update(status="reversed")


def test_reversal_mirrors_the_entry_and_keeps_history(flush_constraints):
    e = capital("5000.00")
    r = reverse_entry(e, reason="Typed wrong amount")
    flush_constraints()
    e.refresh_from_db()
    assert e.status == "reversed"
    assert r.reversal_of == e
    assert balance("1020") == Decimal("0.00")
    assert JournalEntry.objects.count() == 2  # nothing removed
    with pytest.raises(LedgerError, match="already reversed"):
        reverse_entry(e, reason="again")
    with pytest.raises(LedgerError, match="cannot itself be reversed"):
        reverse_entry(r, reason="undo")


def test_posting_writes_audit_log(flush_constraints):
    from apps.core.models import AuditLog

    capital()
    log = AuditLog.objects.get(action="post")
    assert log.after["total"] == "200000.00"
    with pytest.raises(DatabaseError, match="append-only"), transaction.atomic():
        AuditLog.objects.filter(pk=log.pk).update(summary="edited")
    with pytest.raises(DatabaseError, match="append-only"), transaction.atomic():
        AuditLog.objects.filter(pk=log.pk).delete()


@pytest.mark.django_db(transaction=True)
def test_commit_time_check_on_real_commit():
    """Without the test transaction wrapper, an unbalanced raw entry fails at COMMIT."""
    from apps.ledger.models import Account

    with pytest.raises(DatabaseError, match="not valid"):
        with transaction.atomic():
            e = JournalEntry.objects.create(number="RAW2", entry_date=D, narration="raw")
            JournalLine.objects.create(entry=e, account=Account.objects.get(code="1020"), debit=Decimal("10"))
    assert not JournalEntry.objects.filter(number="RAW2").exists()
    assert connection.in_atomic_block is False
