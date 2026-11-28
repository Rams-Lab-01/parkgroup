# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""R3 and R5 - commission eligibility and the VAT rule.

``_check_commission_eligible`` is the server-side gate: the commission mixin
calls it before it raises a bill, so a line that is not eligible can never be
billed - the button being hidden in the view is only the belt to this braces.
"""

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class CommissionLineCompliance(models.Model):
    _inherit = 'property.commission.line'

    # ------------------------------------------------------------------
    # Display
    # ------------------------------------------------------------------
    sgc_eligibility_blockers = fields.Text(
        string='Unmet Conditions',
        compute='_compute_sgc_commission_state',
    )
    sgc_is_eligible = fields.Boolean(
        string='Eligible',
        compute='_compute_sgc_commission_state',
    )
    sgc_vat_registration = fields.Selection(
        selection=[
            ('not_applicable', 'Not Applicable (individual)'),
            ('registered', 'Registered (valid TRN)'),
            ('unregistered_company', 'Company - no TRN on file'),
            ('invalid_trn', 'Company - invalid TRN'),
        ],
        string='Beneficiary VAT Registration',
        compute='_compute_sgc_commission_state',
    )
    sgc_expected_tax_ids = fields.Many2many(
        'account.tax',
        string='Required Tax',
        compute='_compute_sgc_commission_state',
    )
    sgc_tax_mismatch = fields.Boolean(
        string='Tax Needs Correcting',
        compute='_compute_sgc_commission_state',
        help='The tax on this line does not match what the beneficiary registration requires.',
    )

    @api.depends('partner_id', 'contract_id', 'state', 'tax_ids', 'contract_id.state')
    def _compute_sgc_commission_state(self):
        service = self.env['sgc.compliance.service']
        for line in self:
            result = service.check_commission(line)
            line.sgc_eligibility_blockers = '\n'.join(result['blockers'])
            line.sgc_is_eligible = result['ok']
            line.sgc_vat_registration = service.party_vat_registration(line.partner_id)
            company = line.contract_id.company_id or self.env.company
            expected = service._vat_tax_for_company(company) if line.sgc_vat_registration == service.VAT_REGISTERED \
                else self.env['account.tax']
            line.sgc_expected_tax_ids = expected
            current = line.tax_ids
            if expected:
                line.sgc_tax_mismatch = set(expected.ids) != set(current.ids)
            else:
                line.sgc_tax_mismatch = bool(current)

    # ------------------------------------------------------------------
    # R3 - the server-side gate
    # ------------------------------------------------------------------
    def _check_commission_eligible(self):
        """Refuse to raise a bill for a line that is not eligible.

        Called by ``commission.line.mixin._generate_bills`` before any bill is
        created. The VAT rule is checked here too and is **not** overridable -
        a tax fact is not a commercial decision.
        """
        service = self.env['sgc.compliance.service']
        for line in self:
            # Keep whatever the mixin already enforces.
            try:
                super(CommissionLineCompliance, line)._check_commission_eligible()
            except UserError:
                raise
            except Exception:  # noqa: BLE001 - the mixin may not implement it
                pass

            result = service.check_commission(line)
            if not result['ok']:
                raise UserError(_(
                    'Cannot generate a commission bill for %s:\n\n%s'
                ) % (
                    line.contract_id.display_name,
                    '\n'.join('- ' + b for b in result['blockers']),
                ))

            vat_result = service.check_commission_vat(line)
            if not vat_result['ok']:
                raise UserError(_(
                    'Cannot generate a commission bill for %s:\n\n%s'
                ) % (
                    line.contract_id.display_name,
                    '\n'.join('- ' + b for b in vat_result['blockers']),
                ))

    # ------------------------------------------------------------------
    # Approval
    # ------------------------------------------------------------------
    def action_approve(self):
        """Approve the line - blocked until every condition is met.

        When a condition is not met, a warning dialog opens listing every
        unmet condition. The Finance Manager, the GCFO or the CEO can release
        it there with a mandatory reason.
        """
        self.ensure_one()
        service = self.env['sgc.compliance.service']
        result = service.check_commission(self)
        proceed = service.require_or_override(
            result, self._name, self.id, 'approve',
            _('Approving the commission line for %s') % (self.contract_id.display_name or ''),
        )
        if not proceed:
            return self.env['sgc.compliance.override.wizard'].open_for(
                self._name,
                self.id,
                'approve',
                _('Approving the commission line for %s') % (self.contract_id.display_name or ''),
                result['blockers'],
            )
        self.write({'state': 'approved'})
        return True

    def _sgc_apply_override(self, case):
        """Carry out the approval after an override was granted."""
        self.write({'state': 'approved'})
        return True

    # ------------------------------------------------------------------
    # R5 - the tax
    # ------------------------------------------------------------------
    @api.onchange('partner_id')
    def _onchange_partner_id_sgc_vat(self):
        """Suggest the tax the beneficiary's registration requires."""
        for line in self:
            service = self.env['sgc.compliance.service']
            registration = service.party_vat_registration(line.partner_id)
            company = line.contract_id.company_id or self.env.company
            if registration == service.VAT_REGISTERED:
                expected = service._vat_tax_for_company(company)
                if expected:
                    line.tax_ids = [(6, 0, expected.ids)]
            else:
                line.tax_ids = [(5, 0, 0)]

    def action_apply_vat(self):
        """Set the tax to what the beneficiary's registration requires."""
        self.ensure_one()
        service = self.env['sgc.compliance.service']
        registration = service.party_vat_registration(self.partner_id)
        company = self.contract_id.company_id or self.env.company
        if registration == service.VAT_REGISTERED:
            expected = service._vat_tax_for_company(company)
            if not expected:
                raise UserError(_(
                    'No 5%% purchase tax is configured for company %s. Configure it in Accounting '
                    'before applying VAT to this commission.'
                ) % company.display_name)
            self.write({'tax_ids': [(6, 0, expected.ids)]})
        else:
            self.write({'tax_ids': [(5, 0, 0)]})
        return True
