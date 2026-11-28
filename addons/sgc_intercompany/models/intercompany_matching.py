# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class IntercompanyMatchingRule(models.Model):
    _name = 'intercompany.matching.rule'
    _description = 'Intercompany Matching Rule'
    _order = 'priority, sequence, id'

    group_id = fields.Many2one(
        'intercompany.group', required=True, ondelete='cascade',
    )
    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    priority = fields.Integer(
        default=10, help='Lower numbers are evaluated first.',
    )
    active = fields.Boolean(default=True)

    origin_company_id = fields.Many2one(
        'res.company', string='Origin Company',
        help='Leave empty to apply to every origin company in the group.',
    )
    counterpart_company_id = fields.Many2one(
        'res.company', string='Counterpart Company',
        help='Leave empty to apply to every counterpart company.',
    )
    transaction_type_id = fields.Many2one(
        'intercompany.transaction.type', string='Transaction Type',
        help='Leave empty to apply to every transaction type.',
    )

    match_by = fields.Selection(
        [
            ('immutable_link', 'Immutable Link'),
            ('amount_date', 'Amount + Date'),
            ('amount_only', 'Amount Only'),
            ('manual', 'Manual'),
        ],
        default='amount_date', required=True,
    )
    currency_id = fields.Many2one(
        'res.currency', related='group_id.currency_id', store=True,
    )
    amount_tolerance = fields.Monetary(
        currency_field='currency_id', default=1.0,
        help='Maximum absolute amount difference for a candidate match.',
    )
    date_tolerance_days = fields.Integer(
        default=5,
        help='Maximum absolute date difference for an amount+date match.',
    )
    allow_multiple_candidates = fields.Boolean(
        default=False,
        help='When false, multiple candidates raise an exception instead of being matched.',
    )
    allow_partial = fields.Boolean(default=True)


class IntercompanyMatchRun(models.Model):
    _name = 'intercompany.match.run'
    _description = 'Intercompany Matching Run'
    _order = 'create_date desc, id desc'

    name = fields.Char(required=True, copy=False, default='/')
    group_id = fields.Many2one(
        'intercompany.group', required=True, ondelete='restrict',
    )
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    state = fields.Selection(
        [
            ('draft', 'Draft'), ('running', 'Running'), ('done', 'Done'),
        ],
        default='draft', required=True,
    )
    line_ids = fields.One2many(
        'intercompany.match.run.line', 'run_id',
    )
    matched_count = fields.Integer(compute='_compute_counts')
    proposed_count = fields.Integer(compute='_compute_counts')
    exception_count = fields.Integer(compute='_compute_counts')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                date_from = vals.get('date_from') or fields.Date.context_today(self)
                date_to = vals.get('date_to') or date_from
                vals['name'] = _('Match %(from)s - %(to)s') % {
                    'from': date_from, 'to': date_to,
                }
        return super().create(vals_list)

    @api.depends('line_ids.status')
    def _compute_counts(self):
        for run in self:
            run.matched_count = len(run.line_ids.filtered(
                lambda line: line.status == 'confirmed',
            ))
            run.proposed_count = len(run.line_ids.filtered(
                lambda line: line.status == 'proposed',
            ))
            run.exception_count = len(run.line_ids.filtered(
                lambda line: line.status == 'exception',
            ))

    @api.model
    def _cron_run_matching(self):
        groups = self.env['intercompany.group'].search([])
        today = fields.Date.context_today(self)
        for group in groups:
            run = self.create({
                'group_id': group.id,
                'date_from': today,
                'date_to': today,
            })
            run.action_run()
        return True

    def action_run(self):
        self.ensure_one()
        if self.state == 'running':
            raise UserError(_('A matching run is already in progress.'))
        self.write({'state': 'running'})
        self.line_ids.unlink()
        docs = self.env['intercompany.document'].search([
            ('group_id', '=', self.group_id.id),
            ('date', '>=', self.date_from),
            ('date', '<=', self.date_to),
            ('agreement_state', 'in', (
                'awaiting_counterpart', 'counterpart_draft', 'both_posted',
            )),
        ])
        for doc in docs:
            results = doc._run_matching()
            for candidate, method, status, difference in results:
                match = False
                if candidate:
                    match = self.env['intercompany.match'].create({
                        'document_id': doc.id,
                        'counterpart_document_id': candidate.id,
                        'match_method': (
                            'immutable_link'
                            if method == 'immutable_link'
                            else 'candidate'
                        ),
                        'matched_amount': min(
                            doc.amount_total, candidate.amount_total,
                        ),
                        'difference_amount': difference,
                        'state': (
                            'confirmed'
                            if status == 'confirmed'
                            else 'proposed'
                        ),
                        'matched_by': (
                            self.env.user.id
                            if status == 'confirmed'
                            else False
                        ),
                        'matched_at': (
                            fields.Datetime.now()
                            if status == 'confirmed'
                            else False
                        ),
                    })
                    if status == 'confirmed':
                        doc.agreement_state = 'confirmed'
                        candidate.agreement_state = 'confirmed'
                self.env['intercompany.match.run.line'].create({
                    'run_id': self.id,
                    'document_id': doc.id,
                    'counterpart_document_id': candidate.id if candidate else False,
                    'match_id': match.id if match else False,
                    'status': status,
                    'reason': _('Rule: %s') % method,
                })
        self.write({'state': 'done'})
        return True


class IntercompanyMatchRunLine(models.Model):
    _name = 'intercompany.match.run.line'
    _description = 'Intercompany Matching Run Line'
    _order = 'run_id, id'

    run_id = fields.Many2one(
        'intercompany.match.run', required=True, ondelete='cascade',
    )
    document_id = fields.Many2one(
        'intercompany.document', required=True, ondelete='cascade',
    )
    counterpart_document_id = fields.Many2one(
        'intercompany.document', ondelete='cascade',
    )
    match_id = fields.Many2one(
        'intercompany.match', ondelete='cascade',
    )
    status = fields.Selection(
        [
            ('confirmed', 'Confirmed'), ('proposed', 'Proposed'),
            ('exception', 'Exception'),
        ],
        required=True,
    )
    reason = fields.Char()
    currency_id = fields.Many2one(
        'res.currency', related='document_id.currency_id', store=True,
    )
    amount = fields.Monetary(
        currency_field='currency_id', compute='_compute_amount', store=True,
    )

    @api.depends('document_id.amount_total', 'counterpart_document_id.amount_total')
    def _compute_amount(self):
        for line in self:
            if line.counterpart_document_id:
                line.amount = min(
                    line.document_id.amount_total,
                    line.counterpart_document_id.amount_total,
                )
            else:
                line.amount = line.document_id.amount_total


class IntercompanyMatchWizard(models.TransientModel):
    _name = 'intercompany.match.wizard'
    _description = 'Intercompany Manual Match Wizard'
    _transient = True

    origin_document_id = fields.Many2one(
        'intercompany.document', required=True,
    )
    counterpart_document_id = fields.Many2one(
        'intercompany.document', required=True,
    )
    currency_id = fields.Many2one(
        'res.currency', related='origin_document_id.currency_id',
    )
    matched_amount = fields.Monetary(currency_field='currency_id')
    difference_amount = fields.Monetary(
        currency_field='currency_id', readonly=True,
    )
    note = fields.Text()

    @api.onchange('origin_document_id', 'counterpart_document_id')
    def _onchange_documents(self):
        if self.origin_document_id and self.counterpart_document_id:
            self.matched_amount = min(
                self.origin_document_id.amount_total,
                self.counterpart_document_id.amount_total,
            )
            self.difference_amount = abs(
                self.origin_document_id.amount_total
                - self.counterpart_document_id.amount_total
            )

    def action_confirm(self):
        self.ensure_one()
        origin = self.origin_document_id
        counterpart = self.counterpart_document_id
        if origin.company_id == counterpart.company_id:
            raise UserError(_(
                'The two documents must belong to different companies.',
            ))
        if origin.counterpart_company_id != counterpart.company_id:
            raise UserError(_(
                'The documents are not counterparts of each other.',
            ))
        if origin.amount_total <= 0 or counterpart.amount_total <= 0:
            raise UserError(_('Both documents must have a positive amount.'))
        existing = self.env['intercompany.match'].search([
            '|',
            ('document_id', '=', origin.id),
            ('counterpart_document_id', '=', counterpart.id),
            '|',
            ('document_id', '=', counterpart.id),
            ('counterpart_document_id', '=', origin.id),
        ], limit=1)
        if existing:
            raise UserError(_('These documents are already matched.'))
        match = self.env['intercompany.match'].create({
            'document_id': origin.id,
            'counterpart_document_id': counterpart.id,
            'match_method': 'manual',
            'matched_amount': self.matched_amount,
            'difference_amount': self.difference_amount,
            'state': 'confirmed',
            'matched_by': self.env.user.id,
            'matched_at': fields.Datetime.now(),
        })
        origin.agreement_state = 'confirmed'
        counterpart.agreement_state = 'confirmed'
        origin.message_post(body=_(
            'Manually matched to %s by %s.',
            counterpart.display_name, self.env.user.display_name,
        ))
        counterpart.message_post(body=_(
            'Manually matched to %s by %s.',
            origin.display_name, self.env.user.display_name,
        ))
        return {'type': 'ir.actions.act_window_close'}