from odoo import SUPERUSER_ID, _, api, models
from odoo.exceptions import UserError
from odoo.http import request

from .tenant_state import snapshot

# Models a signed-in user must still be able to write while the tenant is read-only:
# logging in, device and presence tracking, user preferences, marking messages as read,
# and saving export templates (export is explicitly allowed by the MSA).
ALWAYS_ALLOWED = frozenset(
    {
        "res.users.log",
        "res.device",
        "res.device.log",
        "res.users.settings",
        "res.users.settings.volumes",
        "bus.presence",
        "mail.presence",
        "discuss.channel.member",
        "mail.notification",
        "ir.exports",
        "ir.exports.line",
        "sgc.tenant.state",
    }
)
# Technical models the framework itself writes under sudo while serving a page (asset
# bundles, sessions, sequences). Only their sudo writes are allowed.
TECHNICAL_PREFIXES = ("ir.", "bus.", "base.", "web_")


class Base(models.AbstractModel):
    """Read-only mode (MSA SGC-MSA-2026-02 section 6): records stay viewable and
    exportable, no new submissions and no edits.

    Applies only to requests made through the web server by real users. Scheduled jobs,
    the Odoo shell and the tenant receiver (which run without an HTTP request) are not
    affected, so the tenant can be restored to Active at any time.
    """

    _inherit = "base"

    @api.model_create_multi
    def create(self, vals_list):
        self._sgc_tenant_guard("create")
        return super().create(vals_list)

    def write(self, vals):
        self._sgc_tenant_guard("write")
        return super().write(vals)

    def unlink(self):
        self._sgc_tenant_guard("unlink")
        return super().unlink()

    def _sgc_tenant_guard(self, operation):
        if self._transient or self._name in ALWAYS_ALLOWED:
            return
        if not request or getattr(request, "db", None) != self.env.cr.dbname:
            return
        if self.env.uid == SUPERUSER_ID:
            return
        if self.env.su and self._name.startswith(TECHNICAL_PREFIXES):
            return
        if self._name == "res.users" and operation == "write":
            return
        info = snapshot(self.env)
        if info.get("state") != "read_only":
            return
        if info.get("reason") == "cancelled":
            raise UserError(
                _("This workspace is read-only: the subscription has ended. You can still view and export your records until the export window closes.")
            )
        raise UserError(
            _("This workspace is read-only because a subscription payment is overdue. You can still view and export your records. Pay the open invoice to restore full access within minutes.")
        )
