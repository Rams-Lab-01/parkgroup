# -*- coding: utf-8 -*-
"""Tiny, always-registrable shim so the wizard can offer a unit filter
dropdown without a hard dependency on the property module.

Rows are filled when the wizard opens for a customer partner: one shim record
per property touched by that partner's account moves.  When the property model
is absent the candidates list stays empty and the selector is hidden in the
view - graceful degradation instead of a hard dependency.
"""

from odoo import api, fields, models


class SoaUnitShim(models.TransientModel):
    _name = "sgc.soa.unit"
    _description = "SOA unit filter candidate"
    _transient_max_count = 200

    wizard_id = fields.Many2one("sgc.soa.statement.wizard")
    unit_id = fields.Integer("Property ID")
    display_name = fields.Char(compute="_compute_display_name")

    def _compute_display_name(self):
        have_property = "property.details" in self.env
        for rec in self:
            if not have_property or not rec.unit_id:
                rec.display_name = ""
            else:
                prop = self.env["property.details"].sudo().browse(rec.unit_id).exists()
                rec.display_name = prop.name or "#%s" % prop.id

    @api.model
    def candidates(self, partner, company):
        """Fill-and-return shim rows for a partner's property activity."""
        if "property_id" not in self.env["account.move"]._fields:
            return self.browse([])
        commercial = partner.commercial_partner_id
        partners = (commercial | commercial.child_ids).ids
        moves = self.env["account.move"].sudo().search([
            ("state", "=", "posted"),
            ("property_id", "!=", False),
            ("company_id", "=", company.id),
            ("partner_id", "in", partners),
        ])
        ids = sorted({p.id for m in moves for p in m.property_id})
        rows = [(0, 0, {"unit_id": pid}) for pid in ids]
        return self.create(rows)
