# -*- coding: utf-8 -*-
"""Hand the three commission summary actions back to the module loader.

They used to sit in a ``<data noupdate="1">`` block.  ``noupdate`` is meant to
protect records users are expected to customise; nobody hand-edits a
``report_name``.  What it actually did was let the source file and the database
diverge until all three actions pointed at a QWeb template that no longer
existed, and it would have done so again on the next rename.  The block is now
``noupdate="0"``, so this migration only has to clear the flag that the previous
load left behind; from then on the loader owns those rows.

A record whose ``ir_model_data.noupdate`` is true is skipped by the loader, so
the flag has to be cleared before the values in the file can land: this script
clears it, and the next upgrade writes the values.  Leaving the flag true while
the source declares ``noupdate="0"`` would be a third divergence of its own.
"""

import logging

_logger = logging.getLogger(__name__)

MODULE = "sgc_offplan_rental_property_management"
ACTIONS = (
    "action_print_commission_summary_sale",
    "action_print_commission_summary_rent",
    "action_print_commission_summary_vendor",
)


def migrate(cr, version):
    cr.execute(
        """
        UPDATE ir_model_data
           SET noupdate = false
         WHERE module = %s
           AND model = 'ir.actions.report'
           AND name = ANY(%s)
           AND noupdate
        """,
        (MODULE, list(ACTIONS)),
    )
    _logger.info("commission summary action noupdate flags cleared: %d row(s)", cr.rowcount)

    cr.execute(
        """
        SELECT d.name, d.noupdate
          FROM ir_model_data d
         WHERE d.module = %s
           AND d.model = 'ir.actions.report'
           AND d.name = ANY(%s)
         ORDER BY d.name
        """,
        (MODULE, list(ACTIONS)),
    )
    for name, noupdate in cr.fetchall():
        if noupdate:
            _logger.error("%s is still noupdate after the migration", name)
        else:
            _logger.info("%s noupdate=%s", name, noupdate)
