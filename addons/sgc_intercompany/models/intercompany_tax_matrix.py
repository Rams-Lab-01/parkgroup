# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class IntercompanyTaxMatrix(models.Model):
    _name = 'intercompany.tax.matrix'
    _description = 'Intercompany Tax Matrix'
    _order = 'company_id, transaction_type_id, effective_from desc'

    group_id = fields.Many2one(
        'intercompany.group', required=True, ondelete='cascade',
    )
    company_id = fields.Many2one(
        'res.company', required=True,
        help='Company whose sales/purchase tax is being configured.',
    )
    transaction_type_id = fields.Many2one(
        'intercompany.transaction.type', required=True,
    )
    registration = fields.Char(
        string='VAT / TRN', help='Optional registration number this treatment applies to.',
    )
    origin_tax_id = fields.Many2one(
        'account.tax', string='Origin Tax',
        domain="[('type_tax_use', '=', 'sale')]",
    )
    counterpart_tax_id = fields.Many2one(
        'account.tax', string='Counterpart Tax',
        domain="[('type_tax_use', '=', 'purchase')]",
    )
    effective_from = fields.Date(
        required=True, default=fields.Date.context_today,
    )
    effective_to = fields.Date()
    approved_by = fields.Many2one('res.users', string='Approved By')
    active = fields.Boolean(default=True)
    notes = fields.Text()

    @api.constrains('effective_from', 'effective_to')
    def _check_dates(self):
        for matrix in self:
            if matrix.effective_to and matrix.effective_from > matrix.effective_to:
                raise ValidationError(_(
                    'The effective-from date cannot be after the effective-to date.',
                ))