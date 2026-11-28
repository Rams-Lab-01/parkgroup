import time

from odoo import fields, models
from odoo.tools.sql import table_exists

STATES = [("active", "Active"), ("grace", "Grace"), ("read_only", "Read-only")]
DOCS = [
    ("pending", "Pending upload"),
    ("submitted", "Under review"),
    ("rejected", "Rejected"),
    ("approved", "Approved"),
    ("expiring", "Licence expiring"),
]
REASONS = [("paid", "Paid"), ("overdue", "Payment overdue"), ("cancelled", "Subscription ended"), ("retention_expired", "Retention expired")]

CACHE_SECONDS = 30
_CACHE = {}


class SgcTenantState(models.Model):
    """One row: the state SGC's Odoo decided for this tenant.

    Written only by the tenant receiver (plain SQL, guarded by ``version`` so an older
    snapshot never overwrites a newer one). Archive and Deletion never reach a running
    tenant: nginx stops serving it first.
    """

    _name = "sgc.tenant.state"
    _description = "Layer 3 tenant state (written by the tenant receiver)"

    state = fields.Selection(STATES, required=True, default="active")
    reason = fields.Selection(REASONS, default="paid")
    docs_status = fields.Selection(DOCS, required=True, default="pending")
    licence_expiry = fields.Date()
    billing_url = fields.Char()
    read_only_until = fields.Date(help="Cancelled subscriptions: last day of the export window.")
    version = fields.Integer(default=0, required=True)


def snapshot(env):
    """The current row as a dict, read with SQL and cached per database for a few seconds.

    Plain SQL on purpose: the receiver writes the table directly, so ORM caches in the
    running workers must not hide its changes for longer than CACHE_SECONDS.
    """
    db = env.cr.dbname
    now = time.monotonic()
    hit = _CACHE.get(db)
    if hit and hit[0] > now:
        return hit[1]
    row = {}
    if table_exists(env.cr, "sgc_tenant_state"):
        env.cr.execute(
            "SELECT state, reason, docs_status, licence_expiry, billing_url, read_only_until"
            "  FROM sgc_tenant_state ORDER BY id LIMIT 1"
        )
        row = env.cr.dictfetchone() or {}
    _CACHE[db] = (now + CACHE_SECONDS, row)
    return row


def clear_cache():
    _CACHE.clear()
