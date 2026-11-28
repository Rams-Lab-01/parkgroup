# -*- coding: utf-8 -*-
"""19.0.2.43 - make the verification verdict log append-only (C6).

The verdict log is correctly excluded from the audit mixin (the verifier must not
write into the chain it verifies), but that left the alert history itself mutable:
an admin could edit or delete a verdict row and erase the record that the chain
once failed.  An auditor's log must be the hardest thing in the estate to alter.

Two layers:

* ORM - ``write`` rejects any change to an evidence column and ``unlink`` always
  raises (models/core/critical_audit_verdict.py).
* Database - this trigger.  The ORM guard does not bind a psql session or any
  other client, so the rule is enforced where it cannot be bypassed in normal
  operation: DELETE and TRUNCATE are always refused, and UPDATE is refused when
  any evidence column changes.  ``alert_fired`` / ``alert_class`` and
  mail.thread's own columns remain updatable, because delivery state is written
  after the verdict is committed (R21).

Honest ceiling: a PostgreSQL superuser with shell access can still
``DROP TABLE`` or ``ALTER TABLE ... DISABLE TRIGGER``.  No in-database control can
prevent that; the mitigation is the off-box copy and access control, not this
trigger.  What the trigger guarantees is that the ordinary paths - ORM, psql,
psycopg, an Odoo SQL console - cannot quietly rewrite or remove a verdict.

Guarded and idempotent: both triggers are dropped before being recreated, so a
re-run changes nothing.
"""

import logging

_logger = logging.getLogger(__name__)

FUNC = 'sgc_audit_verdict_append_only_fn'
TRIG_ROW = 'sgc_audit_verdict_append_only'
TRIG_TRUNC = 'sgc_audit_verdict_no_truncate'

EVIDENCE = (
    'run_at', 'trigger', 'verdict', 'ok', 'event_count', 'last_chain_no',
    'gaps', 'collisions', 'attested', 'unattestable',
    'unattestable_beyond_epoch', 'first_divergence', 'coverage', 'duration_ms',
    'error_text', 'company_id', 'tenant_uuid',
)


def migrate(cr, version):
    new_cols = ', '.join('NEW.' + c for c in EVIDENCE)
    old_cols = ', '.join('OLD.' + c for c in EVIDENCE)
    cr.execute(
        """
        CREATE OR REPLACE FUNCTION %s() RETURNS trigger AS $fn$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'sgc_audit_verdict is append-only: DELETE is not permitted';
            END IF;
            IF TG_OP = 'TRUNCATE' THEN
                RAISE EXCEPTION 'sgc_audit_verdict is append-only: TRUNCATE is not permitted';
            END IF;
            IF (%s) IS DISTINCT FROM (%s) THEN
                RAISE EXCEPTION 'sgc_audit_verdict evidence columns are append-only'
                    USING HINT = 'only alert_fired / alert_class may change after creation';
            END IF;
            RETURN NEW;
        END;
        $fn$ LANGUAGE plpgsql;
        """ % (FUNC, new_cols, old_cols),
    )
    cr.execute('DROP TRIGGER IF EXISTS %s ON sgc_audit_verdict' % TRIG_ROW)
    cr.execute(
        'CREATE TRIGGER %s BEFORE UPDATE OR DELETE ON sgc_audit_verdict '
        'FOR EACH ROW EXECUTE FUNCTION %s()' % (TRIG_ROW, FUNC),
    )
    cr.execute('DROP TRIGGER IF EXISTS %s ON sgc_audit_verdict' % TRIG_TRUNC)
    cr.execute(
        'CREATE TRIGGER %s BEFORE TRUNCATE ON sgc_audit_verdict '
        'FOR EACH STATEMENT EXECUTE FUNCTION %s()' % (TRIG_TRUNC, FUNC),
    )
    cr.execute(
        "select tgname from pg_trigger where tgrelid = 'sgc_audit_verdict'::regclass "
        "and not tgisinternal order by tgname",
    )
    _logger.info('19.0.2.43: verdict append-only triggers = %s', [r[0] for r in cr.fetchall()])

    cr.execute(
        "select count(*) from ir_model_access a join ir_model m on m.id = a.model_id "
        "where m.model = 'sgc.critical.audit.verdict' and (a.perm_write or a.perm_unlink)",
    )
    writable = cr.fetchone()[0]
    if writable:
        _logger.error(
            '19.0.2.43: %s ACL row(s) still grant write/unlink on the verdict log; '
            'expected 0 after security/ir.model.access.csv loads.', writable)
    else:
        _logger.info('19.0.2.43: no ACL row grants write or unlink on the verdict log')

    cr.execute('select count(*) from sgc_audit_verdict')
    _logger.info('19.0.2.43: existing verdict rows = %s (unchanged)', cr.fetchone()[0])
