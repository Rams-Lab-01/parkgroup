# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""KYC approval turns a person into a customer - and only then.

Two things change here:

* the partner is screened **before** the approval, so a confirmed sanctions
  match refuses the approval instead of being discovered afterwards;
* an approved KYC registers the partner as a customer, and a reset or a
  rejection takes that away again, so a revoked KYC cannot leave a live
  customer behind.
"""

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class KYCApplicationCompliance(models.Model):
    _inherit = 'kyc.application'

    sgc_customer_registered = fields.Boolean(
        string='Registered Customer',
        compute='_compute_sgc_customer_registered',
    )

    @api.depends('partner_id', 'state')
    def _compute_sgc_customer_registered(self):
        service = self.env['sgc.compliance.service']
        for record in self:
            record.sgc_customer_registered = service.party_is_registered_customer(record.partner_id)

    # ------------------------------------------------------------------
    # Approval
    # ------------------------------------------------------------------
    def action_approve(self):
        """Screen first, then approve, then register the customer.

        A confirmed sanctions match refuses the approval. A *pending* result
        does not - it goes to the AML officer for review, which is what the
        AML module already schedules.
        """
        screened = self.env['aml.screening.result']
        for rec in self.filtered(lambda r: r.partner_id):
            results = self.env['aml.screening.result'].screen_partner(
                rec.partner_id,
                screening_type='onboarding',
            )
            matches = results.filtered(lambda r: r.state == 'match')
            if matches:
                raise UserError(_(
                    'KYC approval refused for %s: sanctions screening returned a confirmed match. '
                    'The match must be reviewed and cleared (or confirmed) before the KYC can be approved.'
                ) % rec.partner_id.display_name)
            screened |= results

        # aml_compliance reuses these results instead of screening a second time
        res = super(KYCApplicationCompliance, self.with_context(aml_screening_result_ids=screened.ids)).action_approve()

        for rec in self.filtered(lambda r: r.state == 'approved' and r.partner_id):
            rec.partner_id.sudo().write({'customer_rank': 1})
            rec.message_post(
                body=_('%s is now a registered customer.') % rec.partner_id.display_name,
                message_type='notification',
            )

        return res

    # ------------------------------------------------------------------
    # Revocation
    # ------------------------------------------------------------------
    def action_reset_to_draft(self):
        """Take the customer registration away when the KYC is reopened."""
        partners = self.mapped('partner_id')
        res = super().action_reset_to_draft()
        for partner in partners:
            if partner.customer_rank and not partner._sgc_has_other_approved_kyc():
                partner.sudo().write({'customer_rank': 0})
        return res

    def action_reject(self):
        """A rejected KYC must not leave a registered customer behind."""
        partners = self.mapped('partner_id')
        res = super().action_reject()
        for partner in partners:
            if partner.customer_rank and not partner._sgc_has_other_approved_kyc():
                partner.sudo().write({'customer_rank': 0})
        return res
