# -*- coding: utf-8 -*-
import hashlib
import json

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_is_zero


class IntercompanyCloseRun(models.Model):
    _name = 'intercompany.close.run'
    _description = 'Intercompany Close Run'
    _inherit = ['mail.thread']
    _order = 'period_to desc, id desc'

    name = fields.Char(required=True, copy=False, default='/')
    group_id = fields.Many2one(
        'intercompany.group', required=True, ondelete='restrict', tracking=True,
    )
    period_from = fields.Date(required=True, tracking=True)
    period_to = fields.Date(required=True, tracking=True)
    currency_id = fields.Many2one(
        'res.currency', related='group_id.currency_id', store=True,
    )
    state = fields.Selection(
        [
            ('draft', 'Draft'), ('previewed', 'Previewed'),
            ('approved', 'Approved'), ('posted', 'Posted'),
            ('superseded', 'Superseded'), ('cancelled', 'Cancelled'),
        ],
        default='draft', required=True, tracking=True, index=True,
    )
    line_ids = fields.One2many(
        'intercompany.close.run.line', 'close_run_id',
    )
    total_debit = fields.Monetary(
        currency_field='currency_id', compute='_compute_totals', store=True,
    )
    total_credit = fields.Monetary(
        currency_field='currency_id', compute='_compute_totals', store=True,
    )
    difference = fields.Monetary(
        currency_field='currency_id', compute='_compute_totals', store=True,
    )
    input_hash = fields.Char(readonly=True, copy=False)
    destination_company_id = fields.Many2one(
        'res.company', related='group_id.consolidation_company_id', store=True,
    )
    destination_journal_id = fields.Many2one(
        'account.journal', related='group_id.elimination_journal_id', store=True,
    )
    destination_move_id = fields.Many2one(
        'account.move', string='Elimination Move', ondelete='restrict', readonly=True,
        copy=False,
    )
    reversal_move_id = fields.Many2one(
        'account.move', string='Reversal Move', ondelete='restrict', readonly=True,
        copy=False,
    )
    move_history_ids = fields.Many2many(
        'account.move', 'intercompany_close_move_history_rel',
        'close_run_id', 'move_id', readonly=True, copy=False,
        string='Elimination Move History',
    )
    snapshot_json = fields.Text(readonly=True, copy=False)
    snapshot_valid = fields.Boolean(default=False, readonly=True)
    approved_by = fields.Many2one('res.users', readonly=True, tracking=True)
    approved_at = fields.Datetime(readonly=True, tracking=True)
    posted_by = fields.Many2one('res.users', readonly=True, tracking=True)
    posted_at = fields.Datetime(readonly=True, tracking=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'intercompany.close.run',
                ) or '/'
        return super().create(vals_list)

    @api.constrains('period_from', 'period_to')
    def _check_period(self):
        for run in self:
            if run.period_from > run.period_to:
                raise ValidationError(_(
                    'The period start cannot be after the period end.',
                ))

    @api.depends('line_ids.debit', 'line_ids.credit')
    def _compute_totals(self):
        for run in self:
            run.total_debit = sum(run.line_ids.mapped('debit'))
            run.total_credit = sum(run.line_ids.mapped('credit'))
            run.difference = run.total_debit - run.total_credit

    def _documents(self):
        self.ensure_one()
        return self.env['intercompany.document'].search([
            ('group_id', '=', self.group_id.id),
            ('agreement_state', '=', 'confirmed'),
            ('date', '>=', self.period_from),
            ('date', '<=', self.period_to),
            ('group_close_state', '=', 'not_included'),
        ])

    def _check_preview_destination(self):
        if not self.group_id.consolidation_company_id:
            raise UserError(_(
                'Select a consolidation destination before previewing.',
            ))

    def action_preview(self):
        self.ensure_one()
        if self.state not in ('draft', 'previewed'):
            raise UserError(_(
                'Preview is only available in draft or previewed state.',
            ))
        self._check_preview_destination()

        self.line_ids.unlink()
        lines = []
        for doc in self._documents():
            origin_member = doc._origin_member()
            counterpart_member = doc._counterpart_member()
            debit_account = (
                counterpart_member.payable_account_id
                or doc.counterpart_move_id.line_ids.filtered(
                    lambda line: line.account_id.account_type == 'liability_payable'
                ).mapped('account_id')[:1]
            )
            credit_account = (
                origin_member.receivable_account_id
                or doc.origin_move_id.line_ids.filtered(
                    lambda line: line.account_id.account_type == 'asset_receivable'
                ).mapped('account_id')[:1]
            )
            if not debit_account or not credit_account:
                self.env['intercompany.exception'].create({
                    'close_run_id': self.id,
                    'document_id': doc.id,
                    'type': 'mapping_missing',
                    'severity': 'high',
                    'state': 'open',
                    'name': _('Missing elimination account for %s') % doc.name,
                })
                continue
            lines.append((0, 0, {
                'document_id': doc.id,
                'name': _('Eliminate %(name)s') % {'name': doc.name},
                'account_id': debit_account.id,
                'debit': doc.amount_total,
                'credit': 0.0,
                'adjustment_type': 'reciprocal_bs',
            }))
            lines.append((0, 0, {
                'document_id': doc.id,
                'name': _('Eliminate %(name)s') % {'name': doc.name},
                'account_id': credit_account.id,
                'debit': 0.0,
                'credit': doc.amount_total,
                'adjustment_type': 'reciprocal_bs',
            }))

        snapshot = {
            'group': self.group_id.id,
            'period_from': str(self.period_from),
            'period_to': str(self.period_to),
            'documents': self._documents().ids,
            'lines': [
                {
                    'document_id': line.document_id.id,
                    'account_id': line.account_id.id,
                    'debit': line.debit,
                    'credit': line.credit,
                    'adjustment_type': line.adjustment_type,
                }
                for line in self.line_ids
            ],
        }
        self.write({
            'line_ids': lines,
            'state': 'previewed',
            'input_hash': self._compute_input_hash(),
            'snapshot_json': json.dumps(snapshot, sort_keys=True),
            'snapshot_valid': True,
        })
        if not float_is_zero(self.difference, precision_digits=2):
            raise UserError(_(
                'The elimination preview is not balanced by %(difference)s.',
                difference=self.difference,
            ))
        return True

    def _compute_input_hash(self):
        payload = {
            'group': self.group_id.id,
            'period_from': str(self.period_from),
            'period_to': str(self.period_to),
            'documents': self._documents().ids,
        }
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True).encode('utf-8'),
        ).hexdigest()

    def action_approve(self):
        self.ensure_one()
        if self.state != 'previewed':
            raise UserError(_('Only a previewed run can be approved.'))
        if not self.snapshot_valid:
            raise UserError(_('The close run has not been previewed.'))
        if self.input_hash != self._compute_input_hash():
            self.snapshot_valid = False
            raise UserError(_(
                'The source data changed after the preview. '
                'Re-run the preview before approving.',
            ))
        if not float_is_zero(self.difference, precision_digits=2):
            raise UserError(_('The elimination lines must balance before approval.'))
        self.write({
            'state': 'approved',
            'approved_by': self.env.user.id,
            'approved_at': fields.Datetime.now(),
        })
        return True

    def _check_destination_lock(self):
        self.ensure_one()
        destination = self.destination_company_id
        lock_date = destination.fiscalyear_lock_date
        if lock_date and self.period_to <= lock_date:
            self.env['intercompany.exception'].create({
                'close_run_id': self.id,
                'type': 'locked_destination',
                'severity': 'high',
                'state': 'open',
                'name': _('Consolidation destination is locked until %s') % lock_date,
            })
            raise UserError(_(
                'The consolidation destination is locked until %(date)s. '
                'The elimination cannot post at %(period_to)s.',
                date=lock_date, period_to=self.period_to,
            ))

    def action_post(self):
        self.ensure_one()
        if self.state != 'approved':
            raise UserError(_('Only an approved run can be posted.'))
        if self.destination_move_id:
            raise UserError(_('This close run has already been posted.'))
        if not float_is_zero(self.difference, precision_digits=2):
            raise UserError(_('The elimination lines must balance before posting.'))
        if not self.destination_company_id or not self.destination_journal_id:
            raise UserError(_(
                'A consolidation destination and elimination journal are required.',
            ))
        if not self.env.su and not self.env.user.has_group(
            'sgc_intercompany.group_intercompany_manager',
        ):
            raise UserError(_(
                'Only an Intercompany Manager may post an elimination run.',
            ))
        self._check_destination_lock()

        destination = self.destination_company_id
        line_vals = []
        for line in self.line_ids:
            line_vals.append((0, 0, {
                'account_id': line.account_id.id,
                'name': line.name,
                'debit': line.debit,
                'credit': line.credit,
                'partner_id': False,
            }))

        move = self.env['account.move'].with_company(destination).create({
            'company_id': destination.id,
            'journal_id': self.destination_journal_id.id,
            'date': self.period_to,
            'ref': self.name,
            'line_ids': line_vals,
        })
        move.action_post()
        self.write({
            'destination_move_id': move.id,
            'move_history_ids': [(4, move.id)],
            'state': 'posted',
            'posted_by': self.env.user.id,
            'posted_at': fields.Datetime.now(),
        })
        self.line_ids.mapped('document_id').write({
            'group_close_state': 'posted',
        })
        return True

    def action_reopen(self):
        self.ensure_one()
        if self.state != 'posted':
            raise UserError(_('Only a posted run can be reopened.'))
        destination = self.destination_company_id
        reversal = self.env['account.move'].with_company(destination).create({
            'company_id': destination.id,
            'journal_id': self.destination_journal_id.id,
            'date': fields.Date.context_today(self),
            'ref': _('Reversal of %s') % self.name,
            'line_ids': [
                (0, 0, {
                    'account_id': line.account_id.id,
                    'name': _('Reversal of %s') % line.name,
                    'debit': line.credit,
                    'credit': line.debit,
                    'partner_id': False,
                })
                for line in self.line_ids
            ],
        })
        reversal.action_post()
        self.write({
            'reversal_move_id': reversal.id,
            'move_history_ids': [(4, reversal.id)],
            'state': 'approved',
            'posted_at': False,
            'posted_by': False,
        })
        self.line_ids.mapped('document_id').write({
            'group_close_state': 'approved',
        })
        return True


class IntercompanyCloseRunLine(models.Model):
    _name = 'intercompany.close.run.line'
    _description = 'Intercompany Close Run Line'
    _order = 'close_run_id, id'

    close_run_id = fields.Many2one(
        'intercompany.close.run', required=True, ondelete='cascade',
    )
    document_id = fields.Many2one(
        'intercompany.document', ondelete='set null',
    )
    name = fields.Char(required=True)
    currency_id = fields.Many2one(
        'res.currency', related='close_run_id.currency_id', store=True,
    )
    account_id = fields.Many2one('account.account', required=True)
    debit = fields.Monetary(currency_field='currency_id', default=0.0)
    credit = fields.Monetary(currency_field='currency_id', default=0.0)
    adjustment_type = fields.Selection(
        [
            ('reciprocal_bs', 'Reciprocal Balance Sheet'),
            ('period_pl', 'Period P&L'),
            ('ytd_pl', 'YTD P&L'),
            ('approved_timing', 'Approved Timing'),
            ('other', 'Other'),
        ],
        default='reciprocal_bs', required=True,
    )