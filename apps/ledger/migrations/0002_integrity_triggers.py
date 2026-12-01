"""Database-level guarantees for the ledger, so even a bug or a manual SQL session
cannot leave the books unbalanced or silently rewrite history."""

from django.db import migrations

SQL = r"""
-- 1. Journal lines never change once written.
CREATE OR REPLACE FUNCTION ledger_line_immutable() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'Journal lines cannot be changed or deleted (% blocked). Post a reversal.', TG_OP;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER journal_line_immutable
BEFORE UPDATE OR DELETE ON ledger_journalline
FOR EACH ROW EXECUTE FUNCTION ledger_line_immutable();

-- 2. Journal entries: no delete; the only allowed update is posted -> reversed,
--    and only once its reversal entry exists.
CREATE OR REPLACE FUNCTION ledger_entry_guard() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'Journal entry % cannot be deleted. Post a reversal.', OLD.number;
  END IF;
  IF OLD.status = 'posted' AND NEW.status = 'reversed'
     AND NEW.number = OLD.number
     AND NEW.entry_date = OLD.entry_date
     AND NEW.narration = OLD.narration
     AND NEW.source_type = OLD.source_type
     AND NEW.source_id = OLD.source_id
     AND NEW.reversal_of_id IS NOT DISTINCT FROM OLD.reversal_of_id
     AND NEW.posted_by_id IS NOT DISTINCT FROM OLD.posted_by_id
     AND NEW.posted_at = OLD.posted_at THEN
    IF NOT EXISTS (SELECT 1 FROM ledger_journalentry WHERE reversal_of_id = OLD.id) THEN
      RAISE EXCEPTION 'Journal entry % can be marked reversed only after its reversal is posted.', OLD.number;
    END IF;
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'Journal entry % is posted and cannot be edited. Post a reversal.', OLD.number;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER journal_entry_guard
BEFORE UPDATE OR DELETE ON ledger_journalentry
FOR EACH ROW EXECUTE FUNCTION ledger_entry_guard();

-- 3. Every entry balances and has at least two lines, checked at COMMIT.
CREATE OR REPLACE FUNCTION ledger_assert_balanced(entry_pk bigint) RETURNS void AS $$
DECLARE dr numeric; cr numeric; n int;
BEGIN
  SELECT COALESCE(SUM(debit), 0), COALESCE(SUM(credit), 0), COUNT(*)
    INTO dr, cr, n
    FROM ledger_journalline WHERE entry_id = entry_pk;
  IF n < 2 OR dr <> cr THEN
    RAISE EXCEPTION 'Journal entry id % is not valid: debit %, credit %, % lines.', entry_pk, dr, cr, n;
  END IF;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ledger_line_balanced() RETURNS trigger AS $$
BEGIN
  PERFORM ledger_assert_balanced(NEW.entry_id);
  RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION ledger_entry_balanced() RETURNS trigger AS $$
BEGIN
  PERFORM ledger_assert_balanced(NEW.id);
  RETURN NULL;
END;
$$ LANGUAGE plpgsql;

CREATE CONSTRAINT TRIGGER journal_line_balanced
AFTER INSERT ON ledger_journalline
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION ledger_line_balanced();

CREATE CONSTRAINT TRIGGER journal_entry_balanced
AFTER INSERT ON ledger_journalentry
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION ledger_entry_balanced();

-- 4. Nothing is posted into a locked period.
CREATE OR REPLACE FUNCTION ledger_check_period() RETURNS trigger AS $$
DECLARE lock_date date;
BEGIN
  SELECT locked_until INTO lock_date FROM ledger_periodlock WHERE id = 1;
  IF lock_date IS NOT NULL AND NEW.entry_date <= lock_date THEN
    RAISE EXCEPTION 'Books are locked up to %; cannot post on %.', lock_date, NEW.entry_date;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER journal_entry_period
BEFORE INSERT ON ledger_journalentry
FOR EACH ROW EXECUTE FUNCTION ledger_check_period();
"""

REVERSE = r"""
DROP TRIGGER IF EXISTS journal_entry_period ON ledger_journalentry;
DROP TRIGGER IF EXISTS journal_entry_balanced ON ledger_journalentry;
DROP TRIGGER IF EXISTS journal_line_balanced ON ledger_journalline;
DROP TRIGGER IF EXISTS journal_entry_guard ON ledger_journalentry;
DROP TRIGGER IF EXISTS journal_line_immutable ON ledger_journalline;
DROP FUNCTION IF EXISTS ledger_check_period();
DROP FUNCTION IF EXISTS ledger_line_balanced();
DROP FUNCTION IF EXISTS ledger_entry_balanced();
DROP FUNCTION IF EXISTS ledger_assert_balanced(bigint);
DROP FUNCTION IF EXISTS ledger_entry_guard();
DROP FUNCTION IF EXISTS ledger_line_immutable();
"""


class Migration(migrations.Migration):
    dependencies = [("ledger", "0001_initial")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
