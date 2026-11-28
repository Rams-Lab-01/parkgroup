from odoo.tests import HttpCase, tagged

from ..controllers.main import banner
from ..models.tenant_state import clear_cache


@tagged("post_install", "-at_install", "layer3")
class TestTenantState(HttpCase):
    def _set(self, **vals):
        row = self.env.ref("sgc_tenant_state.tenant_state_row")
        row.sudo().write(vals)
        self.env.flush_all()
        clear_cache()

    def test_banner_priorities(self):
        self.assertEqual(banner({"state": "active", "docs_status": "approved"}, False)["level"], "success")
        self.assertEqual(banner({"state": "active", "docs_status": "pending"}, False)["level"], "warning")
        self.assertEqual(banner({"state": "grace", "docs_status": "approved"}, False)["level"], "danger")
        self.assertIsNone(banner({"state": "active", "docs_status": "approved", "billing_url": "https://x"}, False)["billing_url"])
        self.assertEqual(banner({"state": "active", "docs_status": "approved", "billing_url": "https://x"}, True)["billing_url"], "https://x")

    def _rpc_write_partner(self, name):
        partner = self.env["res.partner"].create({"name": "Before"})
        self.env.flush_all()
        self.authenticate("admin", "admin")
        return self.make_jsonrpc_request(
            "/web/dataset/call_kw/res.partner/write",
            {"model": "res.partner", "method": "write", "args": [[partner.id], {"name": name}], "kwargs": {}},
        ), partner

    def test_read_only_blocks_web_writes_but_not_reads(self):
        self._set(state="read_only", reason="overdue")
        with self.assertRaises(Exception) as caught:
            self._rpc_write_partner("After")
        self.assertIn("UserError", str(caught.exception))
        names = self.make_jsonrpc_request(
            "/web/dataset/call_kw/res.partner/search_read",
            {"model": "res.partner", "method": "search_read", "args": [[]], "kwargs": {"fields": ["name"], "limit": 1}},
        )
        self.assertTrue(names)

    def test_active_allows_web_writes(self):
        self._set(state="active", reason="paid")
        result, partner = self._rpc_write_partner("After")
        self.assertTrue(result)

    def test_state_endpoint(self):
        self._set(state="active", docs_status="approved")
        self.authenticate("admin", "admin")
        data = self.make_jsonrpc_request("/sgc_tenant/state", {})
        self.assertEqual(data["label"], "Verified")
