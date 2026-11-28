# -*- coding: utf-8 -*-
# Copyright 2025 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
from odoo import api, fields, models, _
from odoo.exceptions import UserError


class CommissionLine(models.Model):
    _name = 'property.commission.line'
    _inherit = ['commission.line.mixin', 'sgc.critical.audit.mixin']
    _description = 'Sale Commission Distribution Line'

    contract_id = fields.Many2one(
        'sale.contract',
        string='Sale Contract',
        required=True,
        ondelete='cascade',
    )
    currency_id = fields.Many2one(
        'res.currency',
        string='Currency',
        related='contract_id.currency_id',
        store=True,
    )
    computation_type = fields.Selection(
        selection_add=[('property_price', 'Sale Price')],
        ondelete={'property_price': 'set default'},
    )
    base_line_id = fields.Many2one(
        'property.commission.line',
        string='Base Commission Line',
        domain="[('contract_id', '=', contract_id), ('id', '!=', id)]",
        help='The other beneficiary line this percentage is calculated against, '
             'when Computation Type is "Commission Received".',
    )
    auto_generated = fields.Boolean(
        string='Auto Generated',
        default=False,
        readonly=True,
        copy=False,
        help='Set when the weekly eligibility run raised the draft invoice. '
             'Auto-generated records cannot be reset or deleted; finance must '
             'post or cancel the invoice instead.',
    )

    def write(self, vals):
        # A line that already produced an invoice is a financial record: it may
        # not be pushed back to Draft (which would allow a second invoice) and
        # its vendor may only be corrected by Finance, and only after approval.
        if vals.get('state') == 'draft':
            locked = self.sudo().filtered(lambda line: line.bill_id)
            if locked:
                raise UserError(_(
                    'Cannot reset %s to Draft: an invoice has already been '
                    'generated. Cancel the invoice first.'
                ) % ', '.join(locked.mapped('display_name')))
        if 'partner_id' in vals:
            approved = self.sudo().filtered(
                lambda line: line.state in ('approved', 'paid'))
            if approved and not self.env.user.has_group('account.group_account_manager'):
                raise UserError(_(
                    'Only Finance can change the vendor once a commission line '
                    'is approved.'
                ))
        return super().write(vals)

    def unlink(self):
        locked = self.sudo().filtered(lambda line: line.bill_id)
        if locked:
            raise UserError(_(
                'Cannot delete %s: a commission invoice is linked to it.'
            ) % ', '.join(locked.mapped('display_name')))
        return super().unlink()

    @api.depends('contract_id.sale_price', 'computation_type',
                 'commission_percentage', 'commission_fixed_amount', 'base_line_id')
    def _compute_commission_amount(self):
        self._set_commission_amounts()

    def _get_contract_value_base(self):
        self.ensure_one()
        return self.contract_id.sale_price or 0.0

    def _get_base_line(self):
        self.ensure_one()
        return self.base_line_id

    @api.constrains('computation_type', 'base_line_id')
    def _check_base_line(self):
        super()._check_base_line()

    def _get_parent_contract(self):
        self.ensure_one()
        return self.contract_id

    def _check_commission_eligible(self):
        for line in self:
            contract = line.contract_id
            if not contract.is_commission_eligible:
                raise UserError(_(
                    'Cannot generate a commission bill for %s: %s'
                ) % (contract.display_name, contract.commission_ineligible_reason or _('not yet eligible.')))
