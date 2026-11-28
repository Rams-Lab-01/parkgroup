# 19.0.2.55 pre-migrate.
# Wave 1 Step 1: Defect A (unarchive capture) + Defect B (independent
# guard_note_change) live in dev tree; deploy-checkout tag-pinned at
# v19.0.2.55. This migration has no DB-visible change; it exists to
# force a real -u run (R29) and self-log both to the process log (for
# tools/assert_migration_landed.sh's log-fragment check) and to
# ir_logging (persisted DB evidence, per R29's "assert the resulting
# end state directly" clause).
#
# `version` here is the version odoo has RECORDED AS INSTALLED BEFORE
# this upgrade (not the target). Odoo's migration loader only invokes
# this file when actually upgrading a module through 19.0.2.55, so no
# version comparison is needed here; the original `if version !=
# VERSION: return` compared the pre-upgrade version against the
# target and was therefore always true on a real upgrade path,
# silently skipping the self-log every time (found during Wave 1 Step
# 1 scratch validation - the ir_logging row never landed).
import logging
from odoo import SUPERUSER_ID

_logger = logging.getLogger(__name__)
MODULE = 'sgc_offplan_rental_property_management'
VERSION = '19.0.2.55'
LANDED_FRAGMENT = '19.0.2.55 pre-migrate landed'


def migrate(cr, version):
    """Defect A + B fix. No DB-visible change; this migration self-logs (R29)."""
    message = (
        f"{MODULE} {VERSION} pre-migrate landed: Defect A (unarchive "
        f"capture) and Defect B (independent guard_note_change) live in "
        f"dev tree; deploy-checkout tag-pinned at v{VERSION}. "
        f"(pre-upgrade stored version={version})"
    )
    _logger.info(message)
    cr.execute("""
        INSERT INTO ir_logging(create_date, create_uid, name, type,
                               dbname, level, message, path, line, func)
        VALUES (NOW() AT TIME ZONE 'UTC', %s, %s, 'server',
                current_database(), 'INFO', %s, 'migrations/19.0.2.55', 1,
                'pre_migrate_19_0_2_55')
    """, (SUPERUSER_ID, MODULE, message))
