# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class IntercompanyLoanAgreement(models.Model):
    _name = 'intercompany.loan.agreement'
    _description = 'Intercompany Loan Agreement'
    _order = 'name'

    name = fields.Char(required=True)
    group_id = fields.Many2one(
        'intercompany.group', required=True, ondelete='restrict',
    )
    lender_company_id = fields.Many2one(
        'res.company', string='Lender Company', required=True,
    )
    borrower_company_id = fields.Many2one(
        'res.company', string='Borrower Company', required=True,
    )
    currency_id = fields.Many2one(
        'res.currency', required=True,
        default=lambda self: self.env.company.currency_id,
    )
    principal = fields.Monetary(
        currency_field='currency_id', required=True,
    )
    interest_rate = fields.Float(string='Annual Interest Rate %', default=0.0)
    day_count = fields.Selection(
        [('actual_365', 'Actual/365'), ('actual_360', 'Actual/360'),
         ('30_360', '30/360')],
        default='actual_365', required=True,
    )
    rounding = fields.Float(default=2, string='Rounding Decimals')
    start_date = fields.Date(required=True)
    end_date = fields.Date(required=True)
    state = fields.Selection(
        [('draft', 'Draft'), ('active', 'Active'), ('closed', 'Closed')],
        default='draft', required=True,
    )
    lender_account_id = fields.Many2one(
        'account.account', string='Loan Receivable Account', required=True,
    )
    borrower_account_id = fields.Many2one(
        'account.account', string='Loan Payable Account', required=True,
    )
    lender_bank_journal_id = fields.Many2one(
        'account.journal', string='Lender Bank Journal',
        domain="[('type', '=', 'bank')]",
    )
    borrower_bank_journal_id = fields.Many2one(
        'account.journal', string='Borrower Bank Journal',
        domain="[('type', '=', 'bank')]",
    )
    event_ids = fields.One2many(
        'intercompany.loan.event', 'agreement_id',
    )

    @api.constrains('lender_company_id', 'borrower_company_id')
    def _check_companies(self):
        for agreement in self:
            if agreement.lender_company_id == agreement.borrower_company_id:
                raise ValidationError(_(
                    'Lender and borrower companies must be different.',
                ))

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

    def action_activate(self):
        self.ensure_one()
        self.state = 'active'
        return True

    def action_disburse(self):
        """Create the drawdown journal entries in both companies."""
        self.ensure_one()
        if self.state == 'draft':
            self.state = 'active'
        if not self.principal:
            raise UserError(_('The loan principal must be greater than zero.'))

        lender_journal = self._bank_journal(
            self.lender_company_id, self.lender_bank_journal_id,
        )
        borrower_journal = self._bank_journal(
            self.borrower_company_id, self.borrower_bank_journal_id,
        )
        ref = _('Loan drawdown %(name)s') % {'name': self.name}
        lender_move = self._post_entry(
            self.lender_company_id, lender_journal, self.start_date, ref,
            [
                {
                    'account_id': self.lender_account_id.id,
                    'debit': self.principal,
                    'credit': 0.0,
                },
                {
                    'account_id': lender_journal.default_account_id.id,
                    'debit': 0.0,
                    'credit': self.principal,
                },
            ],
        )
        borrower_move = self._post_entry(
            self.borrower_company_id, borrower_journal, self.start_date, ref,
            [
                {
                    'account_id': borrower_journal.default_account_id.id,
                    'debit': self.principal,
                    'credit': 0.0,
                },
                {
                    'account_id': self.borrower_account_id.id,
                    'debit': 0.0,
                    'credit': self.principal,
                },
            ],
        )
        return self.env['intercompany.loan.event'].create({
            'agreement_id': self.id,
            'event_type': 'drawdown',
            'date': self.start_date,
            'amount': self.principal,
            'lender_move_id': lender_move.id,
            'borrower_move_id': borrower_move.id,
            'state': 'posted',
        })

    def action_repay(self, amount, date=False):
        """Create the repayment journal entries in both companies."""
        self.ensure_one()
        if not amount:
            raise UserError(_('The repayment amount must be greater than zero.'))
        lender_journal = self._bank_journal(
            self.lender_company_id, self.lender_bank_journal_id,
        )
        borrower_journal = self._bank_journal(
            self.borrower_company_id, self.borrower_bank_journal_id,
        )
        repayment_date = date or fields.Date.context_today(self)
        ref = _('Loan repayment %(name)s') % {'name': self.name}
        lender_move = self._post_entry(
            self.lender_company_id, lender_journal, repayment_date, ref,
            [
                {
                    'account_id': lender_journal.default_account_id.id,
                    'debit': amount,
                    'credit': 0.0,
                },
                {
                    'account_id': self.lender_account_id.id,
                    'debit': 0.0,
                    'credit': amount,
                },
            ],
        )
        borrower_move = self._post_entry(
            self.borrower_company_id, borrower_journal, repayment_date, ref,
            [
                {
                    'account_id': self.borrower_account_id.id,
                    'debit': amount,
                    'credit': 0.0,
                },
                {
                    'account_id': borrower_journal.default_account_id.id,
                    'debit': 0.0,
                    'credit': amount,
                },
            ],
        )
        return self.env['intercompany.loan.event'].create({
            'agreement_id': self.id,
            'event_type': 'repayment',
            'date': repayment_date,
            'amount': amount,
            'lender_move_id': lender_move.id,
            'borrower_move_id': borrower_move.id,
            'state': 'posted',
        })


class IntercompanyLoanEvent(models.Model):
    _name = 'intercompany.loan.event'
    _description = 'Intercompany Loan Event'
    _order = 'date, id'

    agreement_id = fields.Many2one(
        'intercompany.loan.agreement', required=True, ondelete='cascade',
    )
    event_type = fields.Selection(
        [
            ('drawdown', 'Drawdown'), ('interest_accrual', 'Interest Accrual'),
            ('repayment', 'Repayment'), ('amendment', 'Amendment'),
            ('write_off', 'Write-Off'),
        ],
        required=True,
    )
    date = fields.Date(required=True)
    currency_id = fields.Many2one(
        'res.currency', related='agreement_id.currency_id', store=True,
    )
    amount = fields.Monetary(currency_field='currency_id', required=True)
    lender_move_id = fields.Many2one(
        'account.move', string='Lender Move', ondelete='restrict',
    )
    borrower_move_id = fields.Many2one(
        'account.move', string='Borrower Move', ondelete='restrict',
    )
    state = fields.Selection(
        [('draft', 'Draft'), ('posted', 'Posted'), ('reversed', 'Reversed')],
        default='draft', required=True,
    )


class IntercompanyLoanRepaymentWizard(models.TransientModel):
    _name = 'intercompany.loan.repayment.wizard'
    _description = 'Intercompany Loan Repayment Wizard'
    _transient = True

    agreement_id = fields.Many2one(
        'intercompany.loan.agreement', required=True,
    )
    currency_id = fields.Many2one(
        'res.currency', related='agreement_id.currency_id',
    )
    amount = fields.Monetary(
        currency_field='currency_id', required=True,
    )
    date = fields.Date(
        required=True, default=fields.Date.context_today,
    )

    def action_confirm(self):
        self.ensure_one()
        self.agreement_id.action_repay(self.amount, self.date)
        return {'type': 'ir.actions.act_window_close'}


class IntercompanyShadowLog(models.Model):
    _name = 'intercompany.shadow.log'
    _description = 'Intercompany Shadow Log'
    _order = 'create_date desc, id desc'

    payment_id = fields.Many2one(
        'account.payment', required=True, ondelete='cascade',
    )
    invoice_id = fields.Many2one(
        'account.move', ondelete='set null',
    )
    group_id = fields.Many2one(
        'intercompany.group', required=True, ondelete='cascade',
    )
    company_a_id = fields.Many2one('res.company')
    company_b_id = fields.Many2one('res.company')
    currency_id = fields.Many2one('res.currency')
    amount = fields.Monetary(currency_field='currency_id')
    status = fields.Selection(
        [
            ('proposed', 'Proposed'),
            ('posted', 'Posted'),
            ('skipped', 'Skipped'),
        ],
        default='proposed', required=True,
    )
    reason = fields.Char()