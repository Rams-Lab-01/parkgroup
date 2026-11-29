# -*- coding: utf-8 -*-
import uuid
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_is_zero


class IntercompanyDocument(models.Model):
    _name = 'intercompany.document'
    _description = 'Intercompany Document'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(required=True, copy=False, default='/', tracking=True)
    ic_uid = fields.Char(
        string='Immutable IC ID', required=True, copy=False, readonly=True,
        default=lambda self: uuid.uuid4().hex,
    )
    group_id = fields.Many2one(
        'intercompany.group', required=True, ondelete='restrict', tracking=True,
    )
    company_id = fields.Many2one(
        'res.company', string='Origin Company', required=True, tracking=True,
    )
    counterpart_company_id = fields.Many2one(
        'res.company', string='Counterpart Company', required=True, tracking=True,
    )
    origin_partner_id = fields.Many2one(
        'res.partner', string='Origin Partner', required=True,
        help='Partner used on the origin move, representing the counterpart company.',
    )
    counterpart_partner_id = fields.Many2one(
        'res.partner', string='Counterpart Partner', required=True,
        help='Partner used on the counterpart move, representing the origin company.',
    )
    transaction_type_id = fields.Many2one(
        'intercompany.transaction.type', required=True, tracking=True,
    )
    date = fields.Date(required=True, default=fields.Date.context_today, tracking=True)
    currency_id = fields.Many2one(
        'res.currency', related='company_id.currency_id', store=True, readonly=True,
    )
    amount_untaxed = fields.Monetary(currency_field='currency_id', tracking=True)
    amount_tax = fields.Monetary(currency_field='currency_id', tracking=True)
    amount_total = fields.Monetary(currency_field='currency_id', required=True, tracking=True)

    product_id = fields.Many2one('product.product')
    quantity = fields.Float(default=1.0)
    price_unit = fields.Monetary(currency_field='currency_id')

    origin_move_id = fields.Many2one(
        'account.move', string='Origin Move', ondelete='restrict', readonly=True,
        copy=False,
    )
    counterpart_move_id = fields.Many2one(
        'account.move', string='Counterpart Move', ondelete='restrict', readonly=True,
        copy=False,
    )
    origin_reference = fields.Char()
    counterpart_reference = fields.Char()

    agreement_state = fields.Selection(
        [
            ('awaiting_counterpart', 'Awaiting Counterpart'),
            ('counterpart_draft', 'Counterpart Draft'),
            ('both_posted', 'Both Posted'),
            ('confirmed', 'Confirmed'),
            ('disputed', 'Disputed'),
        ],
        string='Document Agreement', default='awaiting_counterpart',
        required=True, tracking=True, index=True,
    )
    origin_settlement_state = fields.Selection(
        [
            ('open', 'Open'), ('partially_settled', 'Partially Settled'),
            ('settled', 'Settled'), ('reversed', 'Reversed'),
        ],
        string='Origin Settlement', default='open', required=True, tracking=True,
    )
    counterpart_settlement_state = fields.Selection(
        [
            ('open', 'Open'), ('partially_settled', 'Partially Settled'),
            ('settled', 'Settled'), ('reversed', 'Reversed'),
        ],
        string='Counterpart Settlement', default='open', required=True, tracking=True,
    )
    group_close_state = fields.Selection(
        [
            ('not_included', 'Not Included'), ('previewed', 'Previewed'),
            ('approved', 'Approved'), ('posted', 'Posted'),
            ('superseded', 'Superseded'),
        ],
        string='Group Close', default='not_included', required=True, tracking=True,
    )
    agreement_difference = fields.Monetary(
        currency_field='currency_id', tracking=True,
    )
    difference_reason = fields.Char()

    approval_state = fields.Selection(
        [
            ('not_required', 'Not Required'),
            ('pending', 'Pending Approval'),
            ('approved', 'Approved'),
            ('rejected', 'Rejected'),
        ],
        string='Approval', default='not_required', required=True,
        tracking=True, index=True,
    )
    approval_limit = fields.Monetary(
        related='group_id.approval_limit', store=True,
        currency_field='currency_id', readonly=True,
    )
    approval_required = fields.Boolean(
        compute='_compute_approval_required', store=True,
    )
    requested_by = fields.Many2one('res.users', readonly=True)
    requested_at = fields.Datetime(readonly=True)
    approved_by = fields.Many2one('res.users', readonly=True)
    approved_at = fields.Datetime(readonly=True)
    approval_note = fields.Text()

    active = fields.Boolean(default=True)
    is_generated = fields.Boolean(
        string='Generated Counterpart', default=False, readonly=True,
        help='True when this document was generated as the counterpart of another document.',
    )

    match_ids = fields.One2many('intercompany.match', 'document_id')
    settlement_ids = fields.One2many('intercompany.settlement', 'document_id')
    exception_ids = fields.One2many('intercompany.exception', 'document_id')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'intercompany.document',
                ) or '/'
        return super().create(vals_list)

    @api.constrains('company_id', 'counterpart_company_id')
    def _check_companies(self):
        for doc in self:
            if doc.company_id == doc.counterpart_company_id:
                raise ValidationError(_(
                    'Origin and counterpart companies must be different.',
                ))

    @api.depends('amount_total', 'group_id.approval_limit',
                 'transaction_type_id.approval_required')
    def _compute_approval_required(self):
        for doc in self:
            limit = doc.group_id.approval_limit or 0.0
            doc.approval_required = bool(
                doc.transaction_type_id.approval_required
                or (limit and doc.amount_total > limit)
            )

    _APPROVAL_CONTROLLED = {
        'amount_total', 'price_unit', 'quantity', 'company_id',
        'counterpart_company_id', 'origin_partner_id',
        'counterpart_partner_id', 'date', 'transaction_type_id',
    }

    def write(self, vals):
        if (
            'approved' in self.mapped('approval_state')
            and set(vals) & self._APPROVAL_CONTROLLED
        ):
            vals = dict(vals)
            vals.update({
                'approval_state': 'not_required',
                'requested_by': False,
                'requested_at': False,
                'approved_by': False,
                'approved_at': False,
            })
        return super().write(vals)

    def action_request_approval(self):
        self.ensure_one()
        if not self.approval_required:
            self.approval_state = 'not_required'
            return True
        if self.approval_state == 'approved':
            return True
        self.write({
            'approval_state': 'pending',
            'requested_by': self.env.user.id,
            'requested_at': fields.Datetime.now(),
            'approved_by': False,
            'approved_at': False,
        })
        return True

    def action_approve(self):
        self.ensure_one()
        if not self.env.user.has_group(
            'sgc_intercompany.group_intercompany_manager',
        ):
            raise UserError(_(
                'Only an Intercompany Manager can approve this document.',
            ))
        if self.approval_state != 'pending':
            raise UserError(_('The document is not pending approval.'))
        if self.requested_by.id == self.env.user.id:
            raise UserError(_(
                'The requester cannot approve their own document. '
                'A different manager must approve it.',
            ))
        self.write({
            'approval_state': 'approved',
            'approved_by': self.env.user.id,
            'approved_at': fields.Datetime.now(),
        })
        return True

    def action_reject(self, note=False):
        self.ensure_one()
        if not self.env.user.has_group(
            'sgc_intercompany.group_intercompany_manager',
        ):
            raise UserError(_(
                'Only an Intercompany Manager can reject this document.',
            ))
        if self.approval_state != 'pending':
            raise UserError(_('The document is not pending approval.'))
        self.write({
            'approval_state': 'rejected',
            'approved_by': self.env.user.id,
            'approved_at': fields.Datetime.now(),
            'approval_note': note or self.approval_note,
        })
        return True

    def _tax_for(self, company, counterpart=False):
        self.ensure_one()
        matrix = self.env['intercompany.tax.matrix'].search([
            ('group_id', '=', self.group_id.id),
            ('company_id', '=', company.id),
            ('transaction_type_id', '=', self.transaction_type_id.id),
            ('active', '=', True),
            ('effective_from', '<=', self.date),
            '|',
            ('effective_to', '=', False),
            ('effective_to', '>=', self.date),
        ], limit=1)
        if matrix:
            return (
                matrix.counterpart_tax_id
                if counterpart
                else matrix.origin_tax_id
            )
        return False

    def _matching_rules(self):
        self.ensure_one()
        return self.env['intercompany.matching.rule'].search([
            ('group_id', '=', self.group_id.id),
            ('active', '=', True),
            '|', ('origin_company_id', '=', False),
            ('origin_company_id', '=', self.company_id.id),
            '|', ('counterpart_company_id', '=', False),
            ('counterpart_company_id', '=', self.counterpart_company_id.id),
            '|', ('transaction_type_id', '=', False),
            ('transaction_type_id', '=', self.transaction_type_id.id),
        ], order='priority, sequence, id')

    def _candidate_documents(self):
        self.ensure_one()
        return self.env['intercompany.document'].search([
            ('group_id', '=', self.group_id.id),
            ('company_id', '=', self.counterpart_company_id.id),
            ('counterpart_company_id', '=', self.company_id.id),
            ('agreement_state', 'in', ('counterpart_draft', 'both_posted')),
            ('id', '!=', self.id),
        ])

    def _existing_match(self, counterpart):
        self.ensure_one()
        return self.env['intercompany.match'].search([
            '|',
            ('document_id', '=', self.id),
            ('counterpart_document_id', '=', counterpart.id),
            '|',
            ('document_id', '=', counterpart.id),
            ('counterpart_document_id', '=', self.id),
        ], limit=1)

    def _run_matching(self):
        self.ensure_one()
        results = []
        for rule in self._matching_rules():
            if rule.match_by == 'immutable_link':
                for candidate in self._candidate_documents():
                    if self._existing_match(candidate):
                        continue
                    linked = (
                        (
                            self.counterpart_move_id
                            and self.counterpart_move_id == candidate.origin_move_id
                        )
                        or (
                            self.origin_move_id
                            and candidate.counterpart_move_id == self.origin_move_id
                        )
                    )
                    if linked:
                        results.append(
                            (candidate, rule.match_by, 'confirmed', 0.0),
                        )
            elif rule.match_by in ('amount_date', 'amount_only'):
                candidates = []
                for candidate in self._candidate_documents():
                    if self._existing_match(candidate):
                        continue
                    if (
                        abs(self.amount_total - candidate.amount_total)
                        > rule.amount_tolerance
                    ):
                        continue
                    if rule.match_by == 'amount_date':
                        if (
                            abs((self.date - candidate.date).days)
                            > rule.date_tolerance_days
                        ):
                            continue
                    candidates.append(candidate)
                if len(candidates) == 1:
                    results.append((
                        candidates[0],
                        rule.match_by,
                        'proposed',
                        abs(self.amount_total - candidates[0].amount_total),
                    ))
                elif len(candidates) > 1:
                    self.env['intercompany.exception'].create({
                        'document_id': self.id,
                        'type': 'ambiguous_candidate',
                        'severity': 'high',
                        'state': 'open',
                        'name': _(
                            'Multiple matching candidates for %s',
                        ) % self.name,
                    })
                    results.append(
                        (False, rule.match_by, 'exception', 0.0),
                    )
        return results

    @api.model
    def _cron_overdue_counterparts(self):
        threshold = 3
        today = fields.Date.context_today(self)
        docs = self.search([
            ('agreement_state', '=', 'counterpart_draft'),
            ('date', '<=', today - timedelta(days=threshold)),
        ])
        for doc in docs:
            if not self.env['intercompany.exception'].search_count([
                ('document_id', '=', doc.id),
                ('type', '=', 'unposted'),
                ('state', 'in', ('open', 'in_review')),
            ]):
                self.env['intercompany.exception'].create({
                    'document_id': doc.id,
                    'type': 'unposted',
                    'severity': 'medium',
                    'state': 'open',
                    'name': _('Counterpart draft overdue: %s') % doc.name,
                })
        return True

    def _origin_member(self):
        self.ensure_one()
        return self.env['intercompany.group.member'].search([
            ('group_id', '=', self.group_id.id),
            ('company_id', '=', self.company_id.id),
        ], limit=1)

    def _counterpart_member(self):
        self.ensure_one()
        return self.env['intercompany.group.member'].search([
            ('group_id', '=', self.group_id.id),
            ('company_id', '=', self.counterpart_company_id.id),
        ], limit=1)

    def _origin_journal(self):
        self.ensure_one()
        member = self._origin_member()
        return (
            member.sales_journal_id
            or self.transaction_type_id.origin_journal_id
        )

    def _counterpart_journal(self):
        self.ensure_one()
        member = self._counterpart_member()
        return (
            member.purchase_journal_id
            or self.transaction_type_id.counterpart_journal_id
        )

    def _line_price_unit(self):
        """Unit price of the invoice/bill line. Automated documents set price_unit; the form only
        shows the untaxed amount, so a document keyed in by hand would otherwise post at 0."""
        self.ensure_one()
        return self.price_unit or self.amount_untaxed / (self.quantity or 1.0)

    def action_create_origin_move(self):
        """Create a draft origin move in the origin company."""
        self.ensure_one()
        if self.origin_move_id:
            raise UserError(_('The origin move already exists.'))

        journal = self._origin_journal()
        if not journal:
            raise UserError(_(
                'No origin journal is configured for %s.',
                self.company_id.display_name,
            ))

        tax = self._tax_for(self.company_id) or self.transaction_type_id.tax_id
        line_vals = {
            'product_id': self.product_id.id or False,
            'name': self.name,
            'quantity': self.quantity,
            'price_unit': self._line_price_unit(),
        }
        if tax:
            line_vals['tax_ids'] = [(6, 0, tax.ids)]
        if self.transaction_type_id.origin_account_id:
            line_vals['account_id'] = self.transaction_type_id.origin_account_id.id

        move = self.env['account.move'].with_company(self.company_id).create({
            'company_id': self.company_id.id,
            'partner_id': self.origin_partner_id.id,
            'move_type': 'out_invoice',
            'journal_id': journal.id,
            'invoice_date': self.date,
            'ref': self.name,
            'invoice_line_ids': [(0, 0, line_vals)],
        })
        self.write({
            'origin_move_id': move.id,
            'origin_reference': move.name,
            'agreement_state': 'awaiting_counterpart',
        })
        return move

    def action_post_origin(self):
        """Post the origin move, then create a linked draft counterpart."""
        self.ensure_one()
        if self.approval_required and self.approval_state != 'approved':
            self.action_request_approval()
            raise UserError(_(
                'This document requires manager approval before it can be posted.',
            ))
        if not self.origin_move_id:
            self.action_create_origin_move()
        if self.origin_move_id.state != 'posted':
            self.origin_move_id.with_company(self.company_id).action_post()

        self.write({
            'amount_untaxed': self.origin_move_id.amount_untaxed,
            'amount_tax': self.origin_move_id.amount_tax,
            'amount_total': self.origin_move_id.amount_total,
        })

        if self.counterpart_move_id:
            self.agreement_state = 'both_posted'
            self._check_agreement()
            return True

        self._create_counterpart_draft()
        return True

    def _counterpart_tax(self):
        self.ensure_one()
        tax = self._tax_for(self.company_id, counterpart=True)
        if tax:
            return tax
        tax = self.transaction_type_id.counterpart_tax_id
        if tax:
            return tax
        origin_tax = self.transaction_type_id.tax_id
        if origin_tax:
            return self.env['account.tax'].search([
                ('type_tax_use', '=', 'purchase'),
                ('amount', '=', origin_tax.amount),
            ], limit=1)
        return self.env['account.tax']

    def _create_counterpart_draft(self):
        self.ensure_one()
        if self.counterpart_move_id:
            return self.counterpart_move_id

        counterpart_member = self._counterpart_member()
        if not counterpart_member:
            raise UserError(_(
                'No member is configured for %s in this group.',
                self.counterpart_company_id.display_name,
            ))
        journal = self._counterpart_journal()
        if not journal:
            raise UserError(_(
                'No counterpart journal is configured for %s.',
                self.counterpart_company_id.display_name,
            ))

        tax = self._counterpart_tax()
        line_vals = {
            'product_id': self.product_id.id or False,
            'name': self.name,
            'quantity': self.quantity,
            'price_unit': self._line_price_unit(),
        }
        if tax:
            line_vals['tax_ids'] = [(6, 0, tax.ids)]
        if self.transaction_type_id.counterpart_account_id:
            line_vals['account_id'] = self.transaction_type_id.counterpart_account_id.id

        move = self.env['account.move'].with_company(
            self.counterpart_company_id,
        ).create({
            'company_id': self.counterpart_company_id.id,
            'partner_id': self.counterpart_partner_id.id,
            'move_type': 'in_invoice',
            'journal_id': journal.id,
            'invoice_date': self.date,
            'ref': self.name,
            'invoice_origin': self.origin_move_id.name,
            'invoice_line_ids': [(0, 0, line_vals)],
        })
        self.write({
            'counterpart_move_id': move.id,
            'counterpart_reference': move.name,
            'agreement_state': 'counterpart_draft',
        })
        # The generated counterpart must never trigger a mirror-back.
        move.sudo().write({'ref': self.name})
        return move

    def action_post_counterpart(self):
        """Post the counterpart draft. Only allowed in the counterpart company."""
        self.ensure_one()
        if not self.counterpart_move_id:
            raise UserError(_('The counterpart draft does not exist.'))
        if self.env.company.id != self.counterpart_company_id.id:
            raise UserError(_(
                'Only a user in %s may post the counterpart document.',
                self.counterpart_company_id.display_name,
            ))
        if not self.env.su and not (
            self.env.user.has_group(
                'sgc_intercompany.group_intercompany_receiving_approver',
            )
            or self.env.user.has_group(
                'sgc_intercompany.group_intercompany_manager',
            )
        ):
            raise UserError(_(
                'Only a receiving-company approver or an Intercompany Manager '
                'may post the counterpart document.',
            ))
        if self.counterpart_move_id.state != 'posted':
            self.counterpart_move_id.with_company(
                self.counterpart_company_id,
            ).action_post()
        self.agreement_state = 'both_posted'
        self._check_agreement()
        return True

    def _check_agreement(self):
        self.ensure_one()
        if not (self.origin_move_id and self.counterpart_move_id):
            return
        difference = abs(
            self.origin_move_id.amount_total
            - self.counterpart_move_id.amount_total
        )
        self.agreement_difference = difference
        if float_is_zero(
            difference,
            precision_digits=self.currency_id.rounding and 2 or 2,
        ):
            self.agreement_state = 'confirmed'
            return
        if difference <= self.group_id.amount_tolerance:
            self.agreement_state = 'confirmed'
            self.difference_reason = 'amount_tolerance'
            return
        self.agreement_state = 'disputed'
        self.difference_reason = 'amount_mismatch'
        self.env['intercompany.exception'].create({
            'document_id': self.id,
            'type': 'amount_mismatch',
            'severity': 'high',
            'state': 'open',
            'name': _('Amount mismatch on %s') % self.name,
        })

    def action_confirm(self):
        self.ensure_one()
        if self.agreement_state not in ('both_posted', 'confirmed'):
            raise UserError(_(
                'Both documents must be posted before confirming agreement.',
            ))
        self.agreement_state = 'confirmed'
        return True

    def action_dispute(self, reason=False):
        self.ensure_one()
        self.agreement_state = 'disputed'
        self.difference_reason = reason or 'manual_dispute'
        self.env['intercompany.exception'].create({
            'document_id': self.id,
            'type': 'manual_review',
            'severity': 'high',
            'state': 'open',
            'name': _('Manual dispute on %s') % self.name,
        })
        return True

    def action_open_origin(self):
        self.ensure_one()
        if self.origin_move_id and self.origin_move_id.state == 'posted':
            self.origin_move_id.with_company(self.company_id).button_draft()
        return True

    def action_open_counterpart(self):
        self.ensure_one()
        if self.counterpart_move_id and self.counterpart_move_id.state == 'posted':
            self.counterpart_move_id.with_company(
                self.counterpart_company_id,
            ).button_draft()
        return True

    def _bank_journal(self, company):
        journal = self.env['account.journal'].search([
            ('company_id', '=', company.id),
            ('type', '=', 'bank'),
        ], limit=1)
        if not journal:
            raise UserError(_(
                'No bank journal found for %s.',
                company.display_name,
            ))
        return journal

    def _create_payment(self, company, partner, payment_type, amount, date):
        journal = self._bank_journal(company)
        payment = self.env['account.payment'].with_company(company).create({
            'company_id': company.id,
            'partner_id': partner.id,
            'payment_type': payment_type,
            'partner_type': 'customer' if payment_type == 'inbound' else 'supplier',
            'amount': amount,
            'currency_id': company.currency_id.id,
            'date': date,
            'journal_id': journal.id,
        })
        payment.action_post()
        return payment

    def _reconcile_payment_lines(self, payment, move, account):
        payment_lines = payment.move_id.line_ids.filtered(
            lambda line: line.account_id == account and not line.reconciled
        )
        move_lines = move.line_ids.filtered(
            lambda line: (
                line.account_id == account
                and line.display_type == 'payment_term'
                and not line.reconciled
            )
        )
        lines = payment_lines + move_lines
        if lines:
            lines.reconcile()
        return payment_lines, move_lines

    def _record_settlement(self, company, side, amount):
        settlement = self.env['intercompany.settlement'].search([
            ('document_id', '=', self.id),
            ('company_id', '=', company.id),
            ('side', '=', side),
        ], limit=1)
        if not settlement:
            settlement = self.env['intercompany.settlement'].create({
                'document_id': self.id,
                'company_id': company.id,
                'side': side,
            })
        settlement.settled_amount += amount
        total = (
            self.origin_move_id.amount_total
            if side == 'origin'
            else self.counterpart_move_id.amount_total
        )
        residual = total - settlement.settled_amount
        settlement.residual_amount = residual
        settlement.state = (
            'settled'
            if float_is_zero(residual, precision_digits=2)
            else 'partially_settled'
        )
        if side == 'origin':
            self.origin_settlement_state = settlement.state
        else:
            self.counterpart_settlement_state = settlement.state
        return settlement

    def action_register_origin_receipt(self, amount, date=False):
        """Record a receipt in the origin company and reconcile it locally."""
        self.ensure_one()
        if not self.origin_move_id or self.origin_move_id.state != 'posted':
            raise UserError(_('The origin move must be posted first.'))
        member = self._origin_member()
        account = (
            member.receivable_account_id
            or self.origin_move_id.line_ids.filtered(
                lambda line: line.account_id.account_type == 'asset_receivable'
            ).mapped('account_id')[:1]
        )
        if not account:
            raise UserError(_('No receivable account found for the origin move.'))
        payment = self._create_payment(
            self.company_id, self.origin_partner_id, 'inbound', amount,
            date or fields.Date.context_today(self),
        )
        self._reconcile_payment_lines(payment, self.origin_move_id, account)
        return self._record_settlement(self.company_id, 'origin', amount)

    def action_register_counterpart_payment(self, amount, date=False):
        """Record a payment in the counterpart company and reconcile it locally."""
        self.ensure_one()
        if not self.counterpart_move_id or self.counterpart_move_id.state != 'posted':
            raise UserError(_('The counterpart move must be posted first.'))
        member = self._counterpart_member()
        account = (
            member.payable_account_id
            or self.counterpart_move_id.line_ids.filtered(
                lambda line: line.account_id.account_type == 'liability_payable'
            ).mapped('account_id')[:1]
        )
        if not account:
            raise UserError(_('No payable account found for the counterpart move.'))
        payment = self._create_payment(
            self.counterpart_company_id, self.counterpart_partner_id, 'outbound', amount,
            date or fields.Date.context_today(self),
        )
        self._reconcile_payment_lines(payment, self.counterpart_move_id, account)
        return self._record_settlement(
            self.counterpart_company_id, 'counterpart', amount,
        )


class IntercompanyMatch(models.Model):
    _name = 'intercompany.match'
    _description = 'Intercompany Cross-Company Match'
    _order = 'create_date desc, id desc'

    document_id = fields.Many2one(
        'intercompany.document', required=True, ondelete='cascade',
    )
    counterpart_document_id = fields.Many2one(
        'intercompany.document', required=True, ondelete='cascade',
    )
    match_method = fields.Selection(
        [
            ('immutable_link', 'Immutable Link'),
            ('candidate', 'Candidate'),
            ('manual', 'Manual'),
        ],
        default='candidate', required=True,
    )
    currency_id = fields.Many2one(
        'res.currency', related='document_id.currency_id', store=True,
    )
    matched_amount = fields.Monetary(currency_field='currency_id')
    difference_amount = fields.Monetary(currency_field='currency_id')
    state = fields.Selection(
        [
            ('proposed', 'Proposed'), ('confirmed', 'Confirmed'),
            ('rejected', 'Rejected'),
        ],
        default='proposed', required=True,
    )
    matched_by = fields.Many2one('res.users', readonly=True)
    matched_at = fields.Datetime(readonly=True)

    @api.constrains('document_id', 'counterpart_document_id')
    def _check_distinct(self):
        for match in self:
            if match.document_id == match.counterpart_document_id:
                raise ValidationError(_('A document cannot match itself.'))

    def action_confirm(self):
        self.ensure_one()
        self.write({
            'state': 'confirmed',
            'matched_by': self.env.user.id,
            'matched_at': fields.Datetime.now(),
        })
        self.document_id.agreement_state = 'confirmed'
        self.counterpart_document_id.agreement_state = 'confirmed'
        return True

    def action_reject(self):
        self.ensure_one()
        self.state = 'rejected'
        return True


class IntercompanySettlement(models.Model):
    _name = 'intercompany.settlement'
    _description = 'Intercompany Local Settlement'
    _order = 'document_id, company_id, side'

    document_id = fields.Many2one(
        'intercompany.document', required=True, ondelete='cascade',
    )
    company_id = fields.Many2one('res.company', required=True)
    side = fields.Selection(
        [('origin', 'Origin'), ('counterpart', 'Counterpart')],
        required=True,
    )
    currency_id = fields.Many2one(
        'res.currency', related='document_id.currency_id', store=True,
    )
    settled_amount = fields.Monetary(
        currency_field='currency_id', default=0.0,
    )
    residual_amount = fields.Monetary(
        currency_field='currency_id', default=0.0,
    )
    state = fields.Selection(
        [
            ('open', 'Open'), ('partially_settled', 'Partially Settled'),
            ('settled', 'Settled'), ('reversed', 'Reversed'),
        ],
        default='open', required=True,
    )
    full_reconcile_id = fields.Many2one(
        'account.full.reconcile', string='Native Full Reconcile',
        help='Reference to the reconciliation generated by Odoo, never constructed here.',
    )
    partial_reconcile_id = fields.Many2one(
        'account.partial.reconcile', string='Native Partial Reconcile',
        help='Reference to the reconciliation generated by Odoo, never constructed here.',
    )


class IntercompanyException(models.Model):
    _name = 'intercompany.exception'
    _description = 'Intercompany Exception'
    _order = 'create_date desc, id desc'

    name = fields.Char(required=True)
    document_id = fields.Many2one(
        'intercompany.document', ondelete='cascade',
    )
    payment_id = fields.Many2one(
        'account.payment', string='Source Payment', ondelete='cascade',
    )
    close_run_id = fields.Many2one(
        'intercompany.close.run', ondelete='cascade',
    )
    type = fields.Selection(
        [
            ('missing_counterpart', 'Missing Counterpart'),
            ('amount_mismatch', 'Amount Mismatch'),
            ('date_mismatch', 'Date Mismatch'),
            ('duplicate', 'Duplicate'),
            ('unposted', 'Unposted'),
            ('ambiguous_candidate', 'Ambiguous Candidate'),
            ('mapping_missing', 'Mapping Missing'),
            ('cutoff_difference', 'Cutoff Difference'),
            ('locked_destination', 'Locked Destination'),
            ('manual_review', 'Manual Review'),
        ],
        required=True,
    )
    severity = fields.Selection(
        [('low', 'Low'), ('medium', 'Medium'), ('high', 'High')],
        default='medium', required=True,
    )
    state = fields.Selection(
        [
            ('open', 'Open'), ('in_review', 'In Review'),
            ('resolved', 'Resolved'), ('ignored', 'Ignored'),
        ],
        default='open', required=True,
    )
    assigned_to = fields.Many2one('res.users')
    resolution_note = fields.Text()
    resolved_by = fields.Many2one('res.users', readonly=True)
    resolved_at = fields.Datetime(readonly=True)

    def action_assign(self, user_id=False):
        self.ensure_one()
        self.write({
            'state': 'in_review',
            'assigned_to': user_id or self.env.user.id,
        })
        return True

    def action_resolve(self, note=False):
        self.ensure_one()
        if not (note or self.resolution_note):
            raise UserError(_(
                'A resolution note is required before resolving an exception.',
            ))
        self.write({
            'state': 'resolved',
            'resolution_note': note or self.resolution_note,
            'resolved_by': self.env.user.id,
            'resolved_at': fields.Datetime.now(),
        })
        return True

    def action_ignore(self, note=False):
        self.ensure_one()
        if not (note or self.resolution_note):
            raise UserError(_(
                'A reason is required before ignoring an exception.',
            ))
        self.write({
            'state': 'ignored',
            'resolution_note': note or self.resolution_note,
            'resolved_by': self.env.user.id,
            'resolved_at': fields.Datetime.now(),
        })
        return True