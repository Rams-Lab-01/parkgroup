# -*- coding: utf-8 -*-
"""19.0.2.54 - the report discloses the tier-semantics boundary (item 1).

19.0.2.53 corrected the tier classification of guarded writes. Events written
before it may classify a governed write as tier 2, and their empty reason reflects
that **classification** defect, not an absent gate. Those rows are retained,
disclosed and never rewritten. This replaces the Entry-38 disclosure, which Step 1
retired.

Recorded as latent, not migrated: `tier` is a varchar, so ordering and range
comparisons on it are **lexically unsafe** (e.g. `'10' < '2'`).

Guarded, idempotent, self-logging. No chain row, hash or payload is touched.
"""

import logging

_logger = logging.getLogger(__name__)

SENTENCE = 'Tier classification of guarded writes was corrected in 19.0.2.53'
RETIRED = 'does not guarantee capture on governed writes'


def migrate(cr, version):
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
    new_present = cr.fetchone()[0]
    cr.execute(
        """
        SELECT count(*) FROM ir_ui_view v
          JOIN ir_model_data d ON d.res_id = v.id AND d.model = 'ir.ui.view'
         WHERE d.module = 'sgc_offplan_rental_property_management'
           AND d.name = 'report_critical_audit_verification_document'
           AND v.arch_db->>'en_US' LIKE %s
        """,
        ('%' + RETIRED + '%',),
    )
    old_present = cr.fetchone()[0]
    _logger.info('19.0.2.54: tier-boundary sentence present = %s (expected 1)', new_present)
    _logger.info('19.0.2.54: retired Entry-38 sentence still present = %s (expected 0)', old_present)
    if not new_present or old_present:
        _logger.error('19.0.2.54: disclosure state is wrong; the report wording was not replaced cleanly.')

    cr.execute(
        "SELECT count(*) FROM sgc_critical_audit_event "
        "WHERE operation = 'field_change' AND coalesce(reason, '') = ''",
    )
    _logger.info('19.0.2.54: pre-fix field_change rows with an empty reason = %s '
                 '(retained, disclosed, never rewritten)', cr.fetchone()[0])
    cr.execute("SELECT count(*) FROM sgc_critical_audit_event")
    _logger.info('19.0.2.54: chain events = %s (unchanged)', cr.fetchone()[0])
