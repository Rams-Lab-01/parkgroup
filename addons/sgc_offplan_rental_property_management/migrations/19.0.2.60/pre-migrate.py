# 19.0.2.60 pre-migrate.
# Entry 50: delete-with-reason UI workflow. The Tier-1 unlink gate was
# enforced but unreachable: the reason wizard had no UI binding and never
# executed the delete, so the per-transaction reason registration expired with
# the request. This version adds the wizard's delete path and one bound window
# action per gated model. This migration exists to force a real -u run (R29)
# and self-logs to the process log and to ir_logging.
import logging
from odoo import SUPERUSER_ID

_logger = logging.getLogger(__name__)
MODULE = 'sgc_offplan_rental_property_management'
VERSION = '19.0.2.60'
LANDED_FRAGMENT = '19.0.2.60 pre-migrate landed'


def migrate(cr, version):
    """Delete-with-reason workflow. Additive records only; self-logs (R29)."""
    message = (
        f"{MODULE} {VERSION} pre-migrate landed: Tier-1 delete-with-reason "
        f"workflow wired - the reason wizard now performs the governed unlink "
        f"and every gated model gets a bound 'Delete with audit reason' action. "
        f"(pre-upgrade stored version={version})"
    )
    _logger.info(message)
    cr.execute("""
        INSERT INTO ir_logging(create_date, create_uid, name, type,
                               dbname, level, message, path, line, func)
        VALUES (NOW() AT TIME ZONE 'UTC', %s, %s, 'server',
                current_database(), 'INFO', %s, 'migrations/19.0.2.60', 1,
                'pre_migrate_19_0_2_60')
    """, (SUPERUSER_ID, MODULE, message))
