# -*- coding: utf-8 -*-
from odoo import api, models, _
from odoo.exceptions import UserError


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    def write(self, vals):
        res = super().write(vals)
        if vals.get('state') in ('paid', 'in_process'):
            self._auto_intercompany_agency()
        return res

    def _auto_intercompany_agency(self):
        """Create the agency receipt when a payment belongs to another group company."""
        Agency = self.env['sgc.intercompany.agency'].sudo()
        for payment in self:
            if not payment.move_id or payment.move_id.state != 'posted':
                continue
            if self.env['intercompany.document'].sudo().search_count([
                ('payment_id', '=', payment.id),
            ]):
                continue
            group = Agency._find_group(payment.company_id)
            if not group:
                continue
            if group.shadow_mode:
                Agency._shadow_log(payment, group)
                continue
            try:
                Agency._create_from_payment(payment)
            except UserError:
                raise
            except Exception:
                # Never break payment posting; leave the payment for manual review.
                continue