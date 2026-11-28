# 19.0.2.58 pre-migrate.
# Payment-plan due dates anchored to the first due date's day of month
# (operator-reported 2026-09-20). Recurring installments now advance by whole
# calendar months from the line's first due date instead of fixed 30/90/180/365
# day offsets. No DB-visible change (generation-time logic only); this
# migration exists to force a real -u run (R29) and self-log to the process log
# and to ir_logging.
import logging
from odoo import SUPERUSER_ID

_logger = logging.getLogger(__name__)
MODULE = 'sgc_offplan_rental_property_management'
VERSION = '19.0.2.58'
LANDED_FRAGMENT = '19.0.2.58 pre-migrate landed'


def migrate(cr, version):
    """Installment date anchoring fix. No DB-visible change; self-logs (R29)."""
    message = (
        f"{MODULE} {VERSION} pre-migrate landed: payment-plan installments "
        f"anchored to the first due date's day of month (calendar months; "
        f"short months clamp, anchor day restored next step). Existing "
        f"installments are not retro-changed. (pre-upgrade stored version={version})"
    )
    _logger.info(message)
    cr.execute("""
        INSERT INTO ir_logging(create_date, create_uid, name, type,
                               dbname, level, message, path, line, func)
        VALUES (NOW() AT TIME ZONE 'UTC', %s, %s, 'server',
                current_database(), 'INFO', %s, 'migrations/19.0.2.58', 1,
                'pre_migrate_19_0_2_58')
    """, (SUPERUSER_ID, MODULE, message))
