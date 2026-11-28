# 19.0.2.56 pre-migrate.
# Wave 2 first slice (Entry 44): five models wired to the capture mixin with
# field allowlists - payment.schedule, payment.schedule.line, tenancy.inquiry,
# property.image, contract.duration - plus the declared unlink-gate exemption
# for the two operational sub-record models (line/media), operator-approved.
#
# No DB-visible change.  This migration exists to force a real -u run (R29)
# and self-log both to the process log (for tools/assert_migration_landed.sh's
# log-fragment check) and to ir_logging (persisted DB evidence).
#
# `version` is the version odoo has RECORDED AS INSTALLED BEFORE this upgrade
# (see the 19.0.2.55 migration note for the inverted-check defect this pattern
# replaced).
import logging
from odoo import SUPERUSER_ID

_logger = logging.getLogger(__name__)
MODULE = 'sgc_offplan_rental_property_management'
VERSION = '19.0.2.56'
LANDED_FRAGMENT = '19.0.2.56 pre-migrate landed'


def migrate(cr, version):
    """Wave 2 wiring. No DB-visible change; this migration self-logs (R29)."""
    message = (
        f"{MODULE} {VERSION} pre-migrate landed: Wave 2 wiring live - "
        f"payment.schedule, payment.schedule.line, tenancy.inquiry, "
        f"property.image, contract.duration wired with allowlists; "
        f"unlink-gate exemption declared for line/media models "
        f"(pre-upgrade stored version={version})"
    )
    _logger.info(message)
    cr.execute("""
        INSERT INTO ir_logging(create_date, create_uid, name, type,
                               dbname, level, message, path, line, func)
        VALUES (NOW() AT TIME ZONE 'UTC', %s, %s, 'server',
                current_database(), 'INFO', %s, 'migrations/19.0.2.56', 1,
                'pre_migrate_19_0_2_56')
    """, (SUPERUSER_ID, MODULE, message))
