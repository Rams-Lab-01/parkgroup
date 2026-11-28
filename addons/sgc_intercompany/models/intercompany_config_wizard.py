# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class IntercompanyConfigWizard(models.TransientModel):
    _name = 'intercompany.config.wizard'
    _description = 'Intercompany Configuration Wizard'

    group_id = fields.Many2one(
        'intercompany.group', string='Existing Group',
    )
    name = fields.Char(required=True)
    code = fields.Char(required=True)
    parent_company_id = fields.Many2one(
        'res.company', required=True,
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(
        'res.currency', required=True,
        default=lambda self: self.env.company.currency_id,
    )
    approval_limit = fields.Monetary(
        string='Approval Limit', currency_field='currency_id', default=0.0,
    )
    member_ids = fields.One2many(
        'intercompany.config.member', 'wizard_id',
    )
    tax_matrix_ids = fields.One2many(
        'intercompany.config.tax', 'wizard_id',
    )
    preview = fields.Text(readonly=True)
    state = fields.Selection(
        [('draft', 'Draft'), ('review', 'Review')],
        default='draft', required=True,
    )

    def action_populate_members(self):
        """Add every non-superseded company as a member line."""
        companies = self.env['res.company'].search([
            ('name', 'not ilike', '%SUPERSEDED%'),
        ])
        for company in companies:
            if any(
                line.company_id == company
                for line in self.member_ids
            ):
                continue
            self.env['intercompany.config.member'].create({
                'wizard_id': self.id,
                'company_id': company.id,
                'partner_id': company.partner_id.id,
            })
        return True

    def action_preview(self):
        self.ensure_one()
        if not self.member_ids:
            raise UserError(_('Add at least one member company.'))
        lines = [
            _('Group: %(name)s (%(code)s)') % {
                'name': self.name, 'code': self.code,
            },
            _('Parent: %(company)s') % {
                'company': self.parent_company_id.display_name,
            },
            _('Approval limit: %(amount)s') % {
                'amount': self.approval_limit,
            },
            '',
            _('Members:'),
        ]
        for member in self.member_ids:
            lines.append(
                '- %(company)s | partner: %(partner)s | '
                'AR: %(ar)s | AP: %(ap)s | sales journal: %(sj)s | '
                'purchase journal: %(pj)s' % {
                    'company': member.company_id.display_name,
                    'partner': member.partner_id.display_name,
                    'ar': member.receivable_account_id.display_name or '-',
                    'ap': member.payable_account_id.display_name or '-',
                    'sj': member.sales_journal_id.display_name or '-',
                    'pj': member.purchase_journal_id.display_name or '-',
                }
            )
        if self.tax_matrix_ids:
            lines.append('')
            lines.append(_('Tax matrix:'))
            for tax in self.tax_matrix_ids:
                lines.append(
                    '- %(company)s | %(type)s | sale: %(st)s | purchase: %(pt)s' % {
                        'company': tax.company_id.display_name,
                        'type': tax.transaction_type_id.display_name,
                        'st': tax.origin_tax_id.display_name or '-',
                        'pt': tax.counterpart_tax_id.display_name or '-',
                    }
                )
        self.write({
            'preview': '\n'.join(lines),
            'state': 'review',
        })
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def action_apply(self):
        self.ensure_one()
        if not self.name or not self.code:
            raise UserError(_('A group name and code are required.'))
        group = self.group_id
        group_vals = {
            'name': self.name,
            'code': self.code,
            'parent_company_id': self.parent_company_id.id,
            'currency_id': self.currency_id.id,
            'approval_limit': self.approval_limit,
        }
        if group:
            group.write(group_vals)
        else:
            group = self.env['intercompany.group'].create(group_vals)

        for line in self.member_ids:
            member = self.env['intercompany.group.member'].search([
                ('group_id', '=', group.id),
                ('company_id', '=', line.company_id.id),
            ], limit=1)
            vals = {
                'partner_id': line.partner_id.id,
                'role': line.role,
                'ownership_pct': line.ownership_pct,
                'receivable_account_id': line.receivable_account_id.id,
                'payable_account_id': line.payable_account_id.id,
                'clearing_account_id': line.clearing_account_id.id,
                'sales_journal_id': line.sales_journal_id.id,
                'purchase_journal_id': line.purchase_journal_id.id,
                'general_journal_id': line.general_journal_id.id,
                'sequence_prefix': line.sequence_prefix,
            }
            if member:
                member.write(vals)
            else:
                self.env['intercompany.group.member'].create({
                    'group_id': group.id,
                    'company_id': line.company_id.id,
                    **vals,
                })

        for tax in self.tax_matrix_ids:
            matrix = self.env['intercompany.tax.matrix'].search([
                ('group_id', '=', group.id),
                ('company_id', '=', tax.company_id.id),
                ('transaction_type_id', '=', tax.transaction_type_id.id),
                ('effective_from', '=', tax.effective_from),
            ], limit=1)
            vals = {
                'origin_tax_id': tax.origin_tax_id.id,
                'counterpart_tax_id': tax.counterpart_tax_id.id,
                'registration': tax.registration,
                'effective_to': tax.effective_to.id,
                'notes': tax.notes,
                'approved_by': self.env.user.id,
            }
            if matrix:
                matrix.write(vals)
            else:
                self.env['intercompany.tax.matrix'].create({
                    'group_id': group.id,
                    'company_id': tax.company_id.id,
                    'transaction_type_id': tax.transaction_type_id.id,
                    'effective_from': tax.effective_from,
                    **vals,
                })

        return {
            'type': 'ir.actions.act_window',
            'res_model': 'intercompany.group',
            'res_id': group.id,
            'view_mode': 'form',
        }


class IntercompanyConfigMember(models.TransientModel):
    _name = 'intercompany.config.member'
    _description = 'Intercompany Configuration Member'
    _order = 'sequence, id'

    wizard_id = fields.Many2one(
        'intercompany.config.wizard', required=True, ondelete='cascade',
    )
    sequence = fields.Integer(default=10)
    company_id = fields.Many2one(
        'res.company', required=True,
    )
    partner_id = fields.Many2one(
        'res.partner', required=True,
    )
    role = fields.Selection(
        [('parent', 'Parent'), ('subsidiary', 'Subsidiary')],
        default='subsidiary', required=True,
    )
    ownership_pct = fields.Float(default=100.0)
    receivable_account_id = fields.Many2one(
        'account.account', string='IC Receivable Account',
    )
    payable_account_id = fields.Many2one(
        'account.account', string='IC Payable Account',
    )
    clearing_account_id = fields.Many2one(
        'account.account', string='IC Clearing Account',
    )
    sales_journal_id = fields.Many2one(
        'account.journal', string='Sales Journal',
        domain="[('type', '=', 'sale'), ('company_id', '=', company_id)]",
    )
    purchase_journal_id = fields.Many2one(
        'account.journal', string='Purchase Journal',
        domain="[('type', '=', 'purchase'), ('company_id', '=', company_id)]",
    )
    general_journal_id = fields.Many2one(
        'account.journal', string='General Journal',
        domain="[('type', '=', 'general'), ('company_id', '=', company_id)]",
    )
    sequence_prefix = fields.Char()


class IntercompanyConfigTax(models.TransientModel):
    _name = 'intercompany.config.tax'
    _description = 'Intercompany Configuration Tax'
    _order = 'company_id, transaction_type_id'

    wizard_id = fields.Many2one(
        'intercompany.config.wizard', required=True, ondelete='cascade',
    )
    company_id = fields.Many2one('res.company', required=True)
    transaction_type_id = fields.Many2one(
        'intercompany.transaction.type', required=True,
    )
    registration = fields.Char(string='VAT / TRN')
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
    notes = fields.Text()