# -*- coding: utf-8 -*-
"""Assert the sanctions list is keyed on (list_source, un_reference)."""
import logging

from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute(
        "SELECT conname FROM pg_constraint WHERE conname IN "
        "('aml_sanctions_list_source_ref_uniq', 'aml_sanctions_list_name_source_uniq')"
    )
    present = {row[0] for row in cr.fetchall()}
    if 'aml_sanctions_list_source_ref_uniq' not in present or 'aml_sanctions_list_name_source_uniq' in present:
        message = "AML_UPGRADE_POSTCHECK_FAILED: sanctions list key is %s" % sorted(present)
        _logger.error(message)
        raise UserError(message)
