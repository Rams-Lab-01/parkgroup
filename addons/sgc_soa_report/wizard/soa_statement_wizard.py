# -*- coding: utf-8 -*-
"""Statement of Account wizard: period, partner, company and optional unit
filter.  Both artefacts (PDF / XLSX) consume the same service dataset."""

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class SoaStatementWizard(models.TransientModel):
    _name = "sgc.soa.statement.wizard"
    _description = "Partner Statement of Account"
    _transient_max_count = 50

    statement_type = fields.Selection(
        [("customer", "Customer Statement"),
         ("vendor", "Vendor Statement")],
        required=True, default="customer")
    partner_id = fields.Many2one("res.partner", string="Partner",
                                 required=True, index=True)
    company_id = fields.Many2one(
        "res.company", string="Company", required=True,
        default=lambda self: self.env.company)
    date_from = fields.Date(
        string="Period from", required=True,
        default=lambda self: fields.Date.context_today(self).replace(day=1))
    date_to = fields.Date(
        string="Period to", required=True,
        default=fields.Date.context_today)
    unit_id = fields.Many2one(
        "sgc.soa.unit", string="Unit filter",
        help="Restrict the statement to one property/unit.")
    unit_candidates = fields.Many2many(
        "sgc.soa.unit", compute="_compute_unit_candidates")
    unit_visible = fields.Boolean(compute="_compute_unit_visible")

    # ------------------------------------------------------------------
    # Derived state
    # ------------------------------------------------------------------
    @api.depends("partner_id", "company_id")
    def _compute_unit_candidates(self):
        for wizard in self:
            have_property = "property.details" in self.env
            candidates = self.env["sgc.soa.unit"]
            if wizard.partner_id and wizard.company_id and have_property:
                candidates = self.env["sgc.soa.unit"].candidates(
                    wizard.partner_id, wizard.company_id)
            wizard.unit_candidates = candidates

    @api.depends("statement_type", "unit_candidates")
    def _compute_unit_visible(self):
        for wizard in self:
            wizard.unit_visible = (
                wizard.statement_type == "customer"
                and len(wizard.unit_candidates) >= 2)

    @api.onchange("partner_id")
    def _onchange_partner_type_hint(self):
        """Snappy default: vendor statements when the partner is a supplier.
        Customer statements remain the default elsewhere."""
        if self.partner_id:
            p = self.partner_id
            if p.supplier_rank > 0 and p.customer_rank <= 0:
                self.statement_type = "vendor"

    # ------------------------------------------------------------------
    # Defaults / derived helpers used by the views / actions
    # ------------------------------------------------------------------
    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        partner_id = self.env.context.get("default_partner_id") or res.get("partner_id")
        if partner_id and not self.env.context.get("default_statement_type"):
            partner = self.env["res.partner"].browse(partner_id)
            if partner.supplier_rank > 0 and partner.customer_rank <= 0:
                res["statement_type"] = "vendor"
        return res

    def _fmt(self, amount):
        return "{:,.2f}".format(amount or 0.0)

    def _fmt_date(self, value):
        return value.strftime("%d %b %Y") if value else ""

    def _service_unit_ids(self):
        self.ensure_one()
        if self.statement_type != "customer" or not self.unit_id:
            return None
        return [self.unit_id.unit_id]

    def _prepare_data(self):
        self.ensure_one()
        try:
            return self.env["sgc.soa.service"].prepare(
                self.partner_id, self.company_id, self.date_from, self.date_to,
                statement_type=self.statement_type,
                unit_ids=self._service_unit_ids())
        except ValueError as exc:
            raise UserError(str(exc)) from exc

    # ------------------------------------------------------------------
    # Buttons
    # ------------------------------------------------------------------
    def action_print_pdf(self):
        self.ensure_one()
        return self.env["ir.actions.report"]._get_report_from_name(
            "sgc_soa_report.soa_report_pdf"
        ).report_action(self)

    def action_export_xlsx(self):
        self.ensure_one()
        return self.env["ir.actions.report"]._get_report_from_name(
            "sgc_soa_report.soa_report_xlsx"
        ).report_action(self)

    def action_preview_data(self):
        """Sanity button for finance users: the service invariants before
        rendering."""
        self.ensure_one()
        data = self._prepare_data()
        if abs(data["integrity_delta"]) > 0.0:
            raise UserError(_(
                "The statement did not reconcile internally (opening + "
                "movements - ledger closing differs from open items by %s). "
                "Report this to the accounting team.") % data["integrity_delta"])
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Statement checks passed"),
                "message": _("Opening %s - Closing %s - Open items %s") % (
                    data["opening"], data["closing"], data["net_open"]),
                "sticky": False,
                "type": "success",
            },
        }
