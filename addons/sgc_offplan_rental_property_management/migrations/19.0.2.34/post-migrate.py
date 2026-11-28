# -*- coding: utf-8 -*-
"""Point each commission summary action at its own template and report model.

The three actions live in a ``<data noupdate="1">`` block, so the file change
that gives them distinct ``report_name`` values never reaches the database.
They previously shared one ``report_name``, which meant ``'report.' +
report_name`` resolved to a single report model for all three and the class had
to guess the source model from a hard-coded template external id - the guess
could not distinguish a sale contract from a rent contract or a vendor record.

Guarded: only the three known actions are touched, and re-running is a no-op.
"""

import logging

_logger = logging.getLogger(__name__)

MODULE = "sgc_offplan_rental_property_management"
ACTIONS = (
    ("action_print_commission_summary_sale", "commission_summary_sale"),
    ("action_print_commission_summary_rent", "commission_summary_rent"),
    ("action_print_commission_summary_vendor", "commission_summary_vendor"),
)


def migrate(cr, version):
    for action_name, template in ACTIONS:
        cr.execute(
            """
            UPDATE ir_act_report_xml
               SET report_name = %s
             WHERE report_name != %s
               AND id IN (
                   SELECT res_id FROM ir_model_data
                    WHERE module = %s
                      AND model = 'ir.actions.report'
                      AND name = %s
               )
            """,
            (MODULE + "." + template, MODULE + "." + template, MODULE, action_name),
        )
        _logger.info("%s -> %s: %d row(s)", action_name, template, cr.rowcount)
