# 19.0.2.59 pre-migrate.
# Entry 48: adds property.details.trakheesi_qr_code (binary upload) and rewires
# the Portal Publishing form section plus every publishing target (website
# listing, customer portal, both brochure reports) to render the DLD/RERA QR.
# Additive column change, no data rewrite; this migration exists to force a real
# -u run (R29) and self-log to the process log and to ir_logging.
import logging
from odoo import SUPERUSER_ID

_logger = logging.getLogger(__name__)
MODULE = 'sgc_offplan_rental_property_management'
VERSION = '19.0.2.59'
LANDED_FRAGMENT = '19.0.2.59 pre-migrate landed'


def migrate(cr, version):
    """Trakheesi QR field + publishing-target rewiring. Additive only (R29)."""
    message = (
        f"{MODULE} {VERSION} pre-migrate landed: Trakheesi QR code field added "
        f"and wired into the Portal Publishing form section, the website "
        f"listing, the customer portal and both brochure reports. "
        f"(pre-upgrade stored version={version})"
    )
    _logger.info(message)
    cr.execute("""
        INSERT INTO ir_logging(create_date, create_uid, name, type,
                               dbname, level, message, path, line, func)
        VALUES (NOW() AT TIME ZONE 'UTC', %s, %s, 'server',
                current_database(), 'INFO', %s, 'migrations/19.0.2.59', 1,
                'pre_migrate_19_0_2_59')
    """, (SUPERUSER_ID, MODULE, message))
