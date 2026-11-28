from odoo import http
from odoo.http import request

from ..models.tenant_state import snapshot


def banner(info, is_admin, env=None):
    """What the top-bar badge shows. Payment problems outrank document reminders."""
    _ = env._ if env is not None else (lambda text: text)
    state = info.get("state") or "active"
    docs = info.get("docs_status") or "pending"
    result = {"level": "", "label": "", "message": "", "sticky": False}
    if state == "read_only" and info.get("reason") == "cancelled":
        result.update(level="danger", label=_("Read-only"), message=_("The subscription has ended. The workspace is read-only so you can export your data."), sticky=True)
    elif state == "read_only":
        result.update(level="danger", label=_("Read-only: payment overdue"), message=_("A subscription payment is overdue, so the workspace is read-only. Pay the open invoice to restore full access."), sticky=True)
    elif state == "grace":
        result.update(level="danger", label=_("Payment overdue"), message=_("A subscription payment is overdue. Everything still works; please pay the open invoice within 7 days of its due date to avoid read-only mode."), sticky=True)
    elif docs == "rejected":
        result.update(level="warning", label=_("Document rejected"), message=_("Your trade licence copy was not accepted. Please upload a new one under Billing & documents. Your workspace stays fully available."))
    elif docs == "expiring":
        result.update(level="warning", label=_("Licence expiring"), message=_("Your trade licence expires soon. Please upload the renewed licence under Billing & documents."))
    elif docs == "submitted":
        result.update(level="warning", label=_("Documents under review"), message=_("SGC is reviewing your trade licence. Your workspace stays fully available."))
    elif docs == "pending":
        result.update(level="warning", label=_("Documents pending"), message=_("Please upload your trade licence under Billing & documents. Your workspace stays fully available."))
    elif docs == "approved":
        result.update(level="success", label=_("Verified"), message=_("Trade licence approved. Subscription active."))
    result["billing_url"] = info.get("billing_url") if is_admin else None
    return result


class TenantStateController(http.Controller):
    @http.route("/sgc_tenant/state", type="jsonrpc", auth="user")
    def state(self):
        info = snapshot(request.env)
        if not info:
            return {"level": ""}
        return banner(info, request.env.user.has_group("base.group_system"), request.env)
