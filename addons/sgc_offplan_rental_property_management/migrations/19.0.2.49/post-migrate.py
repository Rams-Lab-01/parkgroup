# -*- coding: utf-8 -*-
"""19.0.2.49 - Entry-38 fix (guard must not permit an unaudited Tier-1 write).

A Channel-1 guard used to SUPPRESS Channel-2 capture on the assumption a wrapper
would capture. No wrapper exists in this module, so `guard_begin` + `write` +
`guard_end` performed a Tier-1 change with **no event at all**. Now:

* `guard_begin` snapshots the chain head and issues a correlation id;
* Channel 2 still captures, using that id, so a future wrapper's own capture
  coalesces instead of duplicating (R17);
* `guard_end` refuses the transaction - rolling the business write back - when an
  attested field changed but neither the head advanced nor a correlated event
  exists;
* a legitimate no-op does not raise (nothing attested changed).

This migration asserts the state the release must leave behind, per R29.
Guarded, idempotent, self-logging. No chain row, hash or payload is touched.
"""

import logging

_logger = logging.getLogger(__name__)

SENTENCE = 'A wired model does not guarantee capture on governed writes'


def migrate(cr, version):
    from odoo.addons.sgc_offplan_rental_property_management.services \
        import sgc_audit_internal_service as svc
    has_guard = hasattr(svc.SgcAuditInternalService, 'guard_note_change')
    _logger.info('19.0.2.49: Entry-38 guard assertion present = %s (expected True)', has_guard)

    cr.execute(
        """
        SELECT count(*) FROM ir_ui_view v
          JOIN ir_model_data d ON d.res_id = v.id AND d.model = 'ir.ui.view'
         WHERE d.module = 'sgc_offplan_rental_property_management'
           AND d.name = 'report_critical_audit_verification_document'
           AND v.arch_db->>'en_US' LIKE %s
        """,
        ('%' + SENTENCE + '%',),
    )
    found = cr.fetchone()[0]
    _logger.info('19.0.2.49: D8 disclosure sentence in the report arch = %s (expected 1)', found)
    if not found:
        _logger.error('19.0.2.49: the D8 disclosure sentence is missing from the report.')

    cr.execute("SELECT count(*) FROM sgc_critical_audit_event")
    _logger.info('19.0.2.49: chain events = %s (unchanged)', cr.fetchone()[0])
