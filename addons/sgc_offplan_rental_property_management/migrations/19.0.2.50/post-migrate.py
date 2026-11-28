# -*- coding: utf-8 -*-
"""19.0.2.50 - the reason must reach the event on the WRITE path (Entry 39 residual).

Entry 38 restored capture on guarded writes but left the reason out of the event:
R2's event carried reason=''. A governed write was therefore recorded without the
reason that authorised it, and the registered reason was never consumed - so a
reason could be registered once and reused indefinitely. Both are fixed here:
`get_reason` peeks without consuming, the write path attaches the reason to the
capture, and the reason is consumed only AFTER the capture succeeds (so a rolled
back write does not lose it).

Guarded, idempotent, self-logging. No chain row, hash or payload is touched.
"""

import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    from odoo.addons.sgc_offplan_rental_property_management.services \
        import sgc_audit_internal_service as svc
    has_peek = hasattr(svc.SgcAuditInternalService, 'get_reason')
    _logger.info('19.0.2.50: write-path reason plumbing present = %s (expected True)', has_peek)
    if not has_peek:
        _logger.error('19.0.2.50: get_reason missing; the write path cannot attach the reason.')

    cr.execute(
        """
        SELECT count(*) FROM ir_ui_view v
          JOIN ir_model_data d ON d.res_id = v.id AND d.model = 'ir.ui.view'
         WHERE d.module = 'sgc_offplan_rental_property_management'
           AND d.name = 'report_critical_audit_verification_document'
           AND v.arch_db->>'en_US' LIKE %s
        """,
        ('%does not guarantee capture on governed writes%',),
    )
    _logger.info('19.0.2.50: D8 disclosure sentence present = %s (expected 1)', cr.fetchone()[0])

    cr.execute(
        "SELECT count(*) FROM sgc_critical_audit_event "
        "WHERE operation = 'field_change' AND coalesce(reason, '') = ''",
    )
    _logger.info('19.0.2.50: historical field_change events with an empty reason = %s '
                 '(existing rows are never rewritten; this counts the pre-fix past)',
                 cr.fetchone()[0])
    cr.execute("SELECT count(*) FROM sgc_critical_audit_event")
    _logger.info('19.0.2.50: chain events = %s (unchanged)', cr.fetchone()[0])
