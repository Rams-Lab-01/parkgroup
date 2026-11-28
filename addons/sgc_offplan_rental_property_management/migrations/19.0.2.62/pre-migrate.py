# 19.0.2.62 pre-migrate.
# Entry 52: coverage batch 3 - nine models wired with allowlists
# (maintenance request + line, sale/website inquiries, portal sync log,
# xml feed config, agreement template variables, parent properties,
# legacy property.images). 5 gated, 4 exempt. Capture scope is code,
# not schema; this migration forces a real -u run (R29) and self-logs.
import logging
from odoo import SUPERUSER_ID

_logger = logging.getLogger(__name__)
MODULE = 'sgc_offplan_rental_property_management'
VERSION = '19.0.2.62'
LANDED_FRAGMENT = '19.0.2.62 pre-migrate landed'


def migrate(cr, version):
    """Capture-coverage batch 3. Code-only change; self-logs (R29)."""
    message = (
        f"{MODULE} {VERSION} pre-migrate landed: coverage batch 3 - nine "
        f"models wired with allowlists (5 gated, 4 exempt); expected "
        f"coverage 32/71 -> 41/71; bound delete actions expected 32. "
        f"(pre-upgrade stored version={version})"
    )
    _logger.info(message)
    cr.execute("""
        INSERT INTO ir_logging(create_date, create_uid, name, type,
                               dbname, level, message, path, line, func)
        VALUES (NOW() AT TIME ZONE 'UTC', %s, %s, 'server',
                current_database(), 'INFO', %s, 'migrations/19.0.2.62', 1,
                'pre_migrate_19_0_2_62')
    """, (SUPERUSER_ID, MODULE, message))
