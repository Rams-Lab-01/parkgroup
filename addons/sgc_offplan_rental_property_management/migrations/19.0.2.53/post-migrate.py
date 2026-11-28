# -*- coding: utf-8 -*-
"""19.0.2.53 - a guarded governed write captures as Tier 1, so the reason is recorded.

19.0.2.50 plumbed the reason to the write path but the event still carried
reason='', because `capture_event` stores a reason ONLY on Tier-1 events and the
guarded write was capturing as tier 2. A write performed under a Channel-1 guard
IS a Tier-1 governed operation, so it now captures as tier 1 - which also makes
the tier distribution in the report honest.

Guarded, idempotent, self-logging. No chain row, hash or payload is touched.
"""

import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    cr.execute(
        "SELECT count(*) FROM sgc_critical_audit_event "
        "WHERE operation = 'field_change' AND tier = '1' AND coalesce(reason, '') <> ''",
    )
    _logger.info('19.0.2.53: tier-1 field_change events carrying a reason = %s '
                 '(growth from here confirms the fix; existing rows are never rewritten)',
                 cr.fetchone()[0])
    cr.execute(
        "SELECT count(*) FROM sgc_critical_audit_event "
        "WHERE operation = 'field_change' AND coalesce(reason, '') = ''",
    )
    _logger.info('19.0.2.53: historical field_change events with an empty reason = %s '
                 '(the pre-fix past, retained and disclosed)', cr.fetchone()[0])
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
    _logger.info('19.0.2.53: D8 disclosure sentence present = %s (expected 1)', cr.fetchone()[0])
    cr.execute("SELECT count(*) FROM sgc_critical_audit_event")
    _logger.info('19.0.2.53: chain events = %s (unchanged)', cr.fetchone()[0])
