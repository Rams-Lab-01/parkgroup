# -*- coding: utf-8 -*-
"""Re-key aml.sanctions.list from (listed_name, list_source) to
(list_source, un_reference).

Distinct sanctioned parties routinely share a name; the old key made
imports overwrite one listed person with another and blocked upgrades on
databases holding the full OpenSanctions set. Fail closed (no data change)
if the NEW key already has conflicts; otherwise drop the old constraint so
the model can create the new one.
"""
import logging

from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("SELECT to_regclass('public.aml_sanctions_list')")
    if cr.fetchone()[0] is None:
        return
    cr.execute(
        """
        SELECT COUNT(*) FROM (
            SELECT list_source, un_reference FROM aml_sanctions_list
            WHERE un_reference IS NOT NULL
            GROUP BY list_source, un_reference HAVING COUNT(*) > 1
        ) conflicts
        """
    )
    conflicts = cr.fetchone()[0]
    if conflicts:
        message = (
            "AML_UPGRADE_BLOCKED: duplicate sanctions source/reference groups=%s; "
            "no records modified; approved remediation is required before retrying."
        ) % conflicts
        _logger.error(message)
        raise UserError(message)
    cr.execute(
        "ALTER TABLE aml_sanctions_list DROP CONSTRAINT IF EXISTS aml_sanctions_list_name_source_uniq"
    )
    cr.execute(
        "DELETE FROM ir_model_constraint WHERE name = 'aml_sanctions_list_name_source_uniq'"
    )
    _logger.info("AML: sanctions list re-keyed off (listed_name, list_source).")
