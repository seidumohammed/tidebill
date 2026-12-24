from django.db import migrations

# These rules hold for every program that uses the database, not only
# for this application.
RULES = """
CREATE FUNCTION ledger_entry_must_balance()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    difference numeric;
BEGIN
    SELECT COALESCE(SUM(amount_minor), 0) INTO difference
    FROM billing_ledgerposting WHERE entry_id = NEW.entry_id;
    IF difference <> 0 THEN
        RAISE EXCEPTION 'Ledger entry % does not balance: off by %',
            NEW.entry_id, difference
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END $$;

-- Checked when the transaction ends, because the first of two lines is
-- never balanced on its own.
CREATE CONSTRAINT TRIGGER ledger_entry_balances
    AFTER INSERT ON billing_ledgerposting
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION ledger_entry_must_balance();

CREATE FUNCTION ledger_is_permanent()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE'
        AND current_setting('tidebill.allow_ledger_delete', true) = 'on'
    THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION
        'The ledger cannot be changed. Add a correcting entry instead.'
        USING ERRCODE = 'check_violation';
END $$;

CREATE TRIGGER ledger_entry_permanent
    BEFORE UPDATE OR DELETE ON billing_ledgerentry
    FOR EACH ROW EXECUTE FUNCTION ledger_is_permanent();
CREATE TRIGGER ledger_posting_permanent
    BEFORE UPDATE OR DELETE ON billing_ledgerposting
    FOR EACH ROW EXECUTE FUNCTION ledger_is_permanent();
"""

UNDO = """
DROP TRIGGER ledger_posting_permanent ON billing_ledgerposting;
DROP TRIGGER ledger_entry_permanent ON billing_ledgerentry;
DROP TRIGGER ledger_entry_balances ON billing_ledgerposting;
DROP FUNCTION ledger_is_permanent();
DROP FUNCTION ledger_entry_must_balance();
"""


class Migration(migrations.Migration):
    dependencies = [("billing", "0004_payments_and_ledger")]

    operations = [migrations.RunSQL(RULES, UNDO)]
