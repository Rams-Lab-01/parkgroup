# 19.0.2.61 pre-migrate.
# Entry 51: Wave 2 coverage batch 2 - six config masters wired with field
# allowlists (property.amenities, property.connectivity, property.tag,
# property.specification, property.res.city, certificate.type). Capture scope
# is code, not schema, so there is no DB-visible change; this migration exists
# to force a real -u run (R29) and self-logs to the process log and to
# ir_logging.
import logging
from odoo import SUPERUSER_ID

_logger = logging.getLogger(__name__)
MODULE = 'sgc_offplan_rental_property_management'
VERSION = '19.0.2.61'
LANDED_FRAGMENT = '19.0.2.61 pre-migrate landed'


def migrate(cr, version):
    """Capture-coverage batch 2. Code-only change; self-logs (R29)."""
    message = (
        f"{MODULE} {VERSION} pre-migrate landed: coverage batch 2 - six property/"
        f"certificate masters wired with allowlists, all keeping the Tier-1 "
        f"unlink gate; expected coverage 26/71 -> 32/71. "
        f"(pre-upgrade stored version={version})"
    )
    _logger.info(message)
    cr.execute("""
        INSERT INTO ir_logging(create_date, create_uid, name, type,
                               dbname, level, message, path, line, func)
        VALUES (NOW() AT TIME ZONE 'UTC', %s, %s, 'server',
                current_database(), 'INFO', %s, 'migrations/19.0.2.61', 1,
                'pre_migrate_19_0_2_61')
    """, (SUPERUSER_ID, MODULE, message))
