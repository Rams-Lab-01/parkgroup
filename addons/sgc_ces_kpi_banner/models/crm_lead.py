# -*- coding: utf-8 -*-
from odoo import api, fields, models

from .salesperson_kpi import REFERRAL_SOURCE


class CrmLead(models.Model):
    _inherit = "crm.lead"

    deal_origin = fields.Selection(
        [("direct", "Direct"), ("referral", "Referral"), ("broker", "Broker")],
        string="Deal source", compute="_compute_deal_origin", store=True, readonly=False,
        index=True, tracking=True,
        help="Where the deal came from. Broker when a broker is set, Referral when "
             "Referred By is filled in or the Source is Referral; can be changed by hand.")
    broker_partner_id = fields.Many2one(
        "res.partner", string="Broker", index=True, tracking=True,
        domain=lambda self: self._broker_domain(),
        help="The outside brokerage that brought this deal.")

    @api.model
    def _broker_domain(self):
        if "sgc_is_broker" in self.env["res.partner"]._fields:
            return [("sgc_is_broker", "=", True)]
        return [("is_company", "=", True)]

    # Referred By follows the broker unless someone typed a different name.
    def _follows_broker(self):
        return not self.referred or self.referred == self.broker_partner_id.name

    @api.onchange("broker_partner_id")
    def _onchange_broker_referred(self):
        if self.broker_partner_id and self._origin._follows_broker():
            self.referred = self.broker_partner_id.name

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("broker_partner_id") and not vals.get("referred"):
                vals["referred"] = self.env["res.partner"].browse(vals["broker_partner_id"]).name
        return super().create(vals_list)

    def write(self, vals):
        if vals.get("broker_partner_id") and "referred" not in vals:
            follow = self.filtered(lambda l: l._follows_broker())
            if follow:
                name = self.env["res.partner"].browse(vals["broker_partner_id"]).name
                super(CrmLead, follow).write(dict(vals, referred=name))
                rest = self - follow
                return super(CrmLead, rest).write(vals) if rest else True
        return super().write(vals)

    @api.depends("broker_partner_id", "referred", "source_id")
    def _compute_deal_origin(self):
        for lead in self:
            if lead.broker_partner_id:
                lead.deal_origin = "broker"
            elif lead.referred or REFERRAL_SOURCE in (lead.source_id.name or "").lower():
                lead.deal_origin = "referral"
            elif not lead.deal_origin:
                lead.deal_origin = "direct"
