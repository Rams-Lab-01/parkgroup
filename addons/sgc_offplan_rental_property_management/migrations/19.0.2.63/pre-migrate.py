# 19.0.2.63 pre-migrate.
# Entry 53: coverage batch 4 - crm.lead and property.portal.line wired with
# allowlists (both exempt from the unlink gate by declaration: the core merge
# wizard auto-unlinks leads; portal lines are a line model). Capture scope is
# code, not schema; this migration forces a real -u run (R29) and self-logs.
import logging
from odoo import SUPERUSER_ID

_logger = logging.getLogger(__name__)
MODULE = 'sgc_offplan_rental_property_management'
VERSION = '19.0.2.63'
LANDED_FRAGMENT = '19.0.2.63 pre-migrate landed'


def migrate(cr, version):
    """Capture-coverage batch 4. Code-only change; self-logs (R29)."""
    message = (
        f"{MODULE} {VERSION} pre-migrate landed: coverage batch 4 - crm.lead "
        f"and property.portal.line wired with allowlists (both exempt from the "
        f"unlink gate by declaration); expected coverage 41/71 -> 43/71; "
        f"bound delete actions expected 32 (unchanged). "
        f"(pre-upgrade stored version={version})"
    )
    _logger.info(message)
    cr.execute("""
        INSERT INTO ir_logging(create_date, create_uid, name, type,
                               dbname, level, message, path, line, func)
        VALUES (NOW() AT TIME ZONE 'UTC', %s, %s, 'server',
                current_database(), 'INFO', %s, 'migrations/19.0.2.63', 1,
                'pre_migrate_19_0_2_63')
    """, (SUPERUSER_ID, MODULE, message))
