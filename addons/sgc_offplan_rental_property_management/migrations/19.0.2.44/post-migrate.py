# -*- coding: utf-8 -*-
"""19.0.2.44 - the report states the attestation epoch in the disclosed wording.

Wording-only change to the verification report template plus the standing rule
text.  The exact sentence is used in the report, in the journal and in any
external wording:

    Events 1-15 were written by a superseded writer whose payload serialisation
    cannot be reconstructed. They are retained and disclosed, and are excluded
    from attestation. Attestation is provable for events 16 onward. No row, hash
    or payload has been rewritten or re-baselined.

Guarded, idempotent, self-logging.  No chain row, hash or payload is touched.
"""

import logging

_logger = logging.getLogger(__name__)

SENTENCE_FRAGMENT = 'were written by a superseded writer whose payload serialisation cannot be reconstructed'


def migrate(cr, version):
    cr.execute(
        """
        select count(*)
          from ir_ui_view v
          join ir_model_data d on d.res_id = v.id and d.model = 'ir.ui.view'
         where d.module = %s
           and d.name = 'report_critical_audit_verification_document'
           and v.arch_db->>'en_US' like %s
        """,
        ('sgc_offplan_rental_property_management', '%' + SENTENCE_FRAGMENT + '%'),
    )
    found = cr.fetchone()[0]
    _logger.info('19.0.2.44: report carries the disclosed epoch sentence = %s (expected 1)', found)
    if not found:
        _logger.error(
            '19.0.2.44: the epoch sentence is not present in the verification report arch.')

    cr.execute('select count(*) from sgc_critical_audit_event')
    _logger.info('19.0.2.44: chain events = %s (unchanged; no row, hash or payload touched)',
                 cr.fetchone()[0])
