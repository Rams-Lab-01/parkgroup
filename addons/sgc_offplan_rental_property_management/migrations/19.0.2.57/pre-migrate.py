# 19.0.2.57 pre-migrate.
# Defect fixes (both found 2026-09-20 by the F7 concurrency setup):
# (1) res_users_audit_hooks.py cached protected-group ids under
# ``env.registry`` as a dict key, but Registry is unhashable, so every
# res.users create carrying groups_id raised TypeError and user creation was
# broken. The cache now uses a single per-class slot (model classes are
# built per registry).
# (2) The same hooks keyed the escalation gate on res.users.groups_id, which
# Odoo 19 removed (group_ids). Privilege-escalation grants were therefore
# neither rejected nor captured; the field name is now resolved at runtime.
#
# No DB-visible change.  Self-logs to the process log (for
# tools/assert_migration_landed.sh) and to ir_logging (R29).
import logging
from odoo import SUPERUSER_ID

_logger = logging.getLogger(__name__)
MODULE = 'sgc_offplan_rental_property_management'
VERSION = '19.0.2.57'
LANDED_FRAGMENT = '19.0.2.57 pre-migrate landed'


def migrate(cr, version):
    """res.users creation defect fix. No DB-visible change; self-logs (R29)."""
    message = (
        f"{MODULE} {VERSION} pre-migrate landed: res.users defects fixed - "
        f"(1) unhashable Registry cache key made every create with group_ids "
        f"raise TypeError; (2) escalation gate keyed on removed groups_id, "
        f"now runtime-resolved. (pre-upgrade stored version={version})"
    )
    _logger.info(message)
    cr.execute("""
        INSERT INTO ir_logging(create_date, create_uid, name, type,
                               dbname, level, message, path, line, func)
        VALUES (NOW() AT TIME ZONE 'UTC', %s, %s, 'server',
                current_database(), 'INFO', %s, 'migrations/19.0.2.57', 1,
                'pre_migrate_19_0_2_57')
    """, (SUPERUSER_ID, MODULE, message))
