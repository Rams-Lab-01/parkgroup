# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class IntercompanyCashTransfer(models.Model):
    _name = 'intercompany.cash_transfer'
    _description = 'Intercompany Cash Transfer'
    _order = 'sender_date desc, id desc'

    name = fields.Char(required=True, copy=False, default='/')
    group_id = fields.Many2one(
        'intercompany.group', required=True, ondelete='restrict',
    )
    sender_company_id = fields.Many2one(
        'res.company', string='Sender Company', required=True,
    )
    receiver_company_id = fields.Many2one(
        'res.company', string='Receiver Company', required=True,
    )
    purpose = fields.Selection(
        [
            ('invoice_settlement', 'Invoice Settlement'),
            ('loan_disbursement', 'Loan Disbursement'),
            ('loan_repayment', 'Loan Repayment'),
            ('standalone_funding', 'Standalone Funding'),
        ],
        required=True, default='standalone_funding',
    )
    currency_id = fields.Many2one(
        'res.currency', required=True,
        default=lambda self: self.env.company.currency_id,
    )
    amount = fields.Monetary(currency_field='currency_id', required=True)
    fees = fields.Monetary(currency_field='currency_id', default=0.0)
    fx_rate = fields.Float(default=1.0)
    sender_date = fields.Date(string='Sender Date', required=True)
    receiver_date = fields.Date(string='Receiver Date', required=True)
    value_date = fields.Date(string='Value Date')
    sender_bank_journal_id = fields.Many2one(
        'account.journal', string='Sender Bank Journal',
        domain="[('type', '=', 'bank')]",
    )
    receiver_bank_journal_id = fields.Many2one(
        'account.journal', string='Receiver Bank Journal',
        domain="[('type', '=', 'bank')]",
    )
    cash_in_transit_account_id = fields.Many2one(
        'account.account', string='Cash in Transit Account', required=True,
        help='Must be available in both companies. The balance represents funds in transit.',
    )
    sender_move_id = fields.Many2one(
        'account.move', string='Sender Move', ondelete='restrict', readonly=True,
    )
    receiver_move_id = fields.Many2one(
        'account.move', string='Receiver Move', ondelete='restrict', readonly=True,
    )
    cash_in_transit_balance = fields.Monetary(
        currency_field='currency_id', compute='_compute_cash_in_transit',
        store=True,
    )
    state = fields.Selection(
        [
            ('draft', 'Draft'), ('posted', 'Posted'),
            ('settled', 'Settled'), ('cancelled', 'Cancelled'),
        ],
        default='draft', required=True,
    )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'intercompany.cash_transfer',
                ) or '/'
        return super().create(vals_list)

    @api.constrains('sender_company_id', 'receiver_company_id')
    def _check_companies(self):
        for transfer in self:
            if transfer.sender_company_id == transfer.receiver_company_id:
                raise ValidationError(_(
                    'Sender and receiver companies must be different.',
                ))

    @api.depends('sender_date', 'receiver_date', 'amount')
    def _compute_cash_in_transit(self):
        for transfer in self:
            if transfer.sender_date and transfer.receiver_date:
                transfer.cash_in_transit_balance = (
                    transfer.amount
                    if transfer.sender_date < transfer.receiver_date
                    else 0.0
                )
            else:
                transfer.cash_in_transit_balance = 0.0

    def _bank_journal(self, company, explicit=False):
        journal = explicit or self.env['account.journal'].search([
            ('company_id', '=', company.id),
            ('type', '=', 'bank'),
        ], limit=1)
        if not journal:
            raise UserError(_(
                'No bank journal found for %s.',
                company.display_name,
            ))
        return journal

    def _post_entry(self, company, journal, date, ref, lines):
        move = self.env['account.move'].with_company(company).create({
            'company_id': company.id,
            'journal_id': journal.id,
            'date': date,
            'ref': ref,
            'line_ids': [(0, 0, line) for line in lines],
        })
        move.action_post()
        return move

    def action_post(self):
        """Post sender and receiver legs on their own dates."""
        self.ensure_one()
        if self.state != 'draft':
            raise UserError(_('Only draft cash transfers can be posted.'))

        sender_journal = self._bank_journal(
            self.sender_company_id, self.sender_bank_journal_id,
        )
        receiver_journal = self._bank_journal(
            self.receiver_company_id, self.receiver_bank_journal_id,
        )

        sender_move = self._post_entry(
            self.sender_company_id, sender_journal, self.sender_date,
            _('IC cash transfer out %(name)s') % {'name': self.name},
            [
                {
                    'account_id': self.cash_in_transit_account_id.id,
                    'debit': self.amount,
                    'credit': 0.0,
                },
                {
                    'account_id': sender_journal.default_account_id.id,
                    'debit': 0.0,
                    'credit': self.amount,
                },
            ],
        )
        receiver_move = self._post_entry(
            self.receiver_company_id, receiver_journal, self.receiver_date,
            _('IC cash transfer in %(name)s') % {'name': self.name},
            [
                {
                    'account_id': receiver_journal.default_account_id.id,
                    'debit': self.amount,
                    'credit': 0.0,
                },
                {
                    'account_id': self.cash_in_transit_account_id.id,
                    'debit': 0.0,
                    'credit': self.amount,
                },
            ],
        )
        self.write({
            'sender_move_id': sender_move.id,
            'receiver_move_id': receiver_move.id,
            'state': 'posted',
        })
        return True