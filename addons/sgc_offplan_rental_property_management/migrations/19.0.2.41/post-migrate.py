# -*- coding: utf-8 -*-
"""19.0.2.41 - introduce the scheduled-verification verdict log (Wave 0.3, D13).

Guarded, idempotent, self-logging.  Every statement is a no-op when the state it
targets is already correct, so a re-run changes nothing; each check reports what
it found so a re-run is verifiable from the log alone.

Nothing in this migration touches the audit chain.  The verdict model is
deliberately not wired to ``sgc.critical.audit.mixin``, so persisting a verdict
can never add an event to the chain it verifies.
"""

import logging

from odoo.addons.sgc_offplan_rental_property_management.models.core.critical_audit_chain \
    import ATTESTABLE_EPOCH_CHAIN_NO, EXPECTED_UNATTESTABLE

_logger = logging.getLogger(__name__)

MODULE = 'sgc_offplan_rental_property_management'


def migrate(cr, version):
    _logger.info(
        '19.0.2.41: disclosed epoch baseline - attestable from event %s, '
        'expected unattestable rows %s (no chain row is modified, rehashed or re-baselined)',
        ATTESTABLE_EPOCH_CHAIN_NO + 1, EXPECTED_UNATTESTABLE,
    )

    cr.execute("SELECT to_regclass('public.sgc_audit_verdict')")
    row = cr.fetchone()
    table = row[0] if row else None
    _logger.info('19.0.2.41: verdict table resolved to %s', table)
    if table:
        cr.execute('SELECT count(*) FROM sgc_audit_verdict')
        _logger.info('19.0.2.41: existing verdict rows = %s', cr.fetchone()[0])
    else:
        _logger.info('19.0.2.41: verdict table absent at migration time; the ORM creates it')

    cr.execute(
        """
        SELECT count(*)
          FROM ir_model_access a
          JOIN ir_model m ON m.id = a.model_id
         WHERE m.model = %s
        """,
        ('sgc.critical.audit.verdict',),
    )
    acl = cr.fetchone()[0]
    _logger.info('19.0.2.41: verdict ACL rows = %s', acl)
    if not acl:
        _logger.error(
            '19.0.2.41: the verdict model has no ACL row; non-admin callers will '
            'get AccessError. Check security/ir.model.access.csv.'
        )

    cr.execute(
        """
        SELECT count(*)
          FROM ir_cron c
          JOIN ir_act_server s ON s.id = c.ir_actions_server_id
          JOIN ir_model m ON m.id = s.model_id
         WHERE m.model = %s AND c.active
        """,
        ('sgc.critical.audit.verdict',),
    )
    _logger.info('19.0.2.41: active verification crons = %s', cr.fetchone()[0])
