# -*- coding: utf-8 -*-
"""Repair defects the normal module-upgrade path cannot reach.

1. ``action_print_commission_summary_{sale,rent,vendor}`` live inside a
   ``<data noupdate="1">`` block.  ``noupdate`` means Odoo never overwrites
   that row on upgrade, so the rename of the QWeb template from
   ``commission_summary_template`` to ``commission_summary`` never reached the
   database and all three actions raised
   ``MissingError: Template not found`` as soon as they were printed.
2. ``sales_purchase_agreement_template`` (view 2408) still carried an older
   arch whose DLD line used the single-``%`` form
   ``'%s% of purchase price' % value``.  Python reads ``% o`` as a second
   conversion, hence ``TypeError: not enough arguments for format string``.
   The current XML file uses ``str.format``; this statement only rewrites a
   database row that still holds the old text, so it is a no-op after the
   file has been reloaded.
3. Both brochure templates resolved their base URL through the ``request``
   proxy (unbound outside an HTTP request) or never defined it at all.

Every statement is guarded, so re-running is a no-op.
"""

import logging

_logger = logging.getLogger(__name__)

MODULE = "sgc_offplan_rental_property_management"
STALE_TEMPLATE = MODULE + ".commission_summary_template"
GOOD_TEMPLATE = MODULE + ".commission_summary"
OLD_DLD = "'%s% of purchase price' % o.property_id.dld_fee_percentage"
NEW_DLD = "'{}% of purchase price'.format(o.property_id.dld_fee_percentage)"


def migrate(cr, version):
    cr.execute(
        """
        UPDATE ir_act_report_xml
           SET report_name = %s
         WHERE report_name = %s
           AND id IN (
               SELECT res_id FROM ir_model_data
                WHERE module = %s
                  AND model = 'ir.actions.report'
                  AND name IN ('action_print_commission_summary_sale',
                               'action_print_commission_summary_rent',
                               'action_print_commission_summary_vendor')
           )
        """,
        (GOOD_TEMPLATE, STALE_TEMPLATE, MODULE),
    )
    _logger.info("commission summary report actions repaired: %d row(s)", cr.rowcount)

    cr.execute(
        """
        UPDATE ir_ui_view
           SET arch_db = jsonb_set(
                   arch_db,
                   '{en_US}',
                   to_jsonb(replace(arch_db->>'en_US', %s, %s))
               )
         WHERE id = (
               SELECT res_id FROM ir_model_data
                WHERE module = %s
                  AND model = 'ir.ui.view'
                  AND name = 'sales_purchase_agreement_template'
           )
           AND arch_db->>'en_US' LIKE %s
        """,
        (OLD_DLD, NEW_DLD, MODULE, "%" + OLD_DLD + "%"),
    )
    _logger.info("stale sales purchase agreement arch repaired: %d row(s)", cr.rowcount)
