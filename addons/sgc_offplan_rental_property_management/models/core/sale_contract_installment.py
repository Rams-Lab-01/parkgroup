# -*- coding: utf-8 -*-
# Copyright 2025 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
import re
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

SOON_STATES = ('spa_signed', 'certificate_issued', 'in_progress', 'handover')


class SaleContractInstallment(models.Model):
    _name = 'sale.contract.installment'
    _description = 'Sale Contract Installment'
    _inherit = ['sgc.critical.audit.mixin']
    _order = 'contract_id, sequence, due_date'

    contract_id = fields.Many2one(
        'sale.contract',
        string='Sale Contract',
        required=True,
        ondelete='cascade',
        index=True,
    )
    name = fields.Char(string='Description', required=True)
    sequence = fields.Integer(string='Sequence', default=10)
    due_date = fields.Date(string='Due Date')
    amount = fields.Monetary(
        string='Amount',
        currency_field='currency_id',
    )
    currency_id = fields.Many2one(
        'res.currency',
        string='Currency',
        related='contract_id.currency_id',
        store=True,
        readonly=True,
    )
    percentage = fields.Float(
        string='Percentage (%)', digits=(5, 2),
        compute='_compute_percentage', store=True, readonly=False,
        help='Share of the contract sale price. Worked out from the amount unless set explicitly '
             '(plans generated from a payment schedule pass their own).',
    )
    invoice_id = fields.Many2one(
        'account.move',
        string='Invoice',
        ondelete='set null',
        index=True,
        help='Customer invoice generated for this installment.',
    )
    state = fields.Selection([
        ('pending', 'Pending'),
        ('invoiced', 'Invoiced'),
        ('paid', 'Paid'),
        ('partial', 'Partially Paid'),
        ('overdue', 'Overdue'),
        ('cancelled', 'Cancelled'),
    ], string='Status', compute='_compute_state', store=True, default='pending')
    payment_date = fields.Date(
        string='Payment Date',
        compute='_compute_payment_date',
        store=True,
        readonly=False,
        help='Date the payment was actually received. Auto-filled from the '
             'settling payment/reconciliation of the linked invoice; can be '
             'adjusted manually.',
    )
    notes = fields.Text(string='Notes')

    @api.depends('amount', 'contract_id.sale_price')
    def _compute_percentage(self):
        for line in self:
            price = line.contract_id.sale_price
            line.percentage = round(line.amount / price * 100.0, 2) if price else 0.0

    @api.constrains('amount', 'contract_id')
    def _check_within_sale_price(self):
        self.contract_id._check_installments_within_price()

    @api.depends('invoice_id.payment_state', 'invoice_id.amount_residual',
                 'invoice_id.amount_total', 'invoice_id.state',
                 'due_date')
    def _compute_state(self):
        today = fields.Date.context_today(self)
        for line in self:
            inv = line.invoice_id
            if inv and inv.state == 'cancel':
                # A cancelled *invoice* does not cancel the *installment*: the
                # customer still owes it, and the auto-invoice cron must be able
                # to re-issue it. Only a genuinely cancelled installment (one
                # with no invoice and a cancelled state set elsewhere) is
                # excluded. Mapping this to 'cancelled' silently dropped the
                # line from the plan and its overdue.
                line.state = 'overdue' if line.due_date and line.due_date < today else 'pending'
                continue
            if inv and inv.state == 'posted':
                ps = inv.payment_state
                # migration: in_payment (settled by a posted receipt, residual 0) counts as paid
                if ps in ('paid', 'in_payment'):
                    line.state = 'paid'
                elif ps == 'partial':
                    line.state = 'partial'
                elif ps in ('not_paid', 'reversed'):
                    line.state = 'overdue' if line.due_date and line.due_date < today else 'invoiced'
                else:
                    line.state = 'invoiced'
                continue
            if line.due_date and line.due_date < today:
                line.state = 'overdue'
            else:
                line.state = 'pending'

    @api.depends('invoice_id.state', 'invoice_id.payment_state',
                 'invoice_id.invoice_date',
                 'invoice_id.line_ids.matched_debit_ids.max_date',
                 'invoice_id.line_ids.matched_credit_ids.max_date',
                 'due_date')
    def _compute_payment_date(self):
        """Auto-fill the payment date from the linked invoice.

        The real collection date is the date the invoice's receivable was
        settled, i.e. the reconciliation (partial) date. When no
        reconciliation exists yet (e.g. the invoice is only partially paid),
        fall back to the invoice date, then the installment due date.
        """
        for line in self:
            inv = line.invoice_id
            date = False
            if inv and inv.state == 'posted' and \
                    inv.payment_state in ('paid', 'in_payment', 'partial'):
                reconciles = inv.line_ids.mapped('matched_debit_ids') \
                    | inv.line_ids.mapped('matched_credit_ids')
                dates = [r.max_date for r in reconciles if r.max_date]
                date = max(dates) if dates else (inv.invoice_date or line.due_date)
            line.payment_date = date

    def action_generate_invoice(self):
        self.ensure_one()
        self._generate_invoices(post=True)
        return True

    def action_generate_invoices_bulk(self):
        return self._generate_invoices(post=True)

    def _generate_invoices(self, post=False, invoice_date=None):
        """Invoice each line. ``invoice_date`` (a receipt's date) raises it
        early: invoice and due date both move to that day."""
        AccountMove = self.env['account.move']
        for line in self:
            # A cancelled invoice is replaced (the test and the business both
            # require re-issue); only a live invoice blocks generation.
            if line.invoice_id and line.invoice_id.state != 'cancel':
                continue
            contract = line.contract_id
            if not contract.buyer_id:
                raise UserError(_('Cannot generate invoice for installment on contract %s - no buyer is set.') % contract.display_name)
            product = line._get_invoice_product()
            line_vals = {
                'name': _('%s - %s') % (contract.display_name, line.name),
                'quantity': 1,
                'price_unit': line.amount,
            }
            if product:
                line_vals['product_id'] = product.id
                if product.taxes_id:
                    line_vals['tax_ids'] = [(6, 0, product.taxes_id.ids)]
                income_account = product.product_tmpl_id._get_product_accounts().get('income')
                if income_account:
                    line_vals['account_id'] = income_account.id
            # Per company, the account PGRE books installments on (PRES Unearned Income, PBR Unearned Revenue):
            # system parameter sgc_property.installment_account.<company id> = account id. Unset = product's account.
            acc_id = self.env['ir.config_parameter'].sudo().get_param(
                'sgc_property.installment_account.%s' % contract.company_id.id)
            if acc_id and acc_id.isdigit():
                line_vals['account_id'] = int(acc_id)
            # Reuse the contract's existing OC reference so the PGRE sync can
            # recognise this invoice as the twin of the source installment
            # instead of creating another copy on its next poll.
            ref = line.name
            for existing in contract.invoice_ids:
                match = re.search(r'(OC/\d{4}/\d+)', existing.ref or '')
                if match:
                    ref = '%s - %s' % (match.group(1), line.name)
                    break
            vals = {
                'move_type': 'out_invoice',
                'partner_id': contract.buyer_id.id,
                'invoice_date': invoice_date or line.due_date or fields.Date.context_today(self),
                'invoice_origin': contract.name,
                'ref': ref,
                'sold_id': contract.id,
                'currency_id': contract.currency_id.id,
                'invoice_line_ids': [(0, 0, line_vals)],
            }
            # Set the due date explicitly: with no payment term Odoo keeps the
            # creation day, so a bill raised 5 days early showed overdue at once.
            vals['invoice_date_due'] = vals['invoice_date']
            move = AccountMove.create(vals)
            if post:
                move.action_post()
            line.invoice_id = move.id

    def _apply_open_advances(self):
        """Apply unallocated customer receipts to the just-created invoices.

        Only payments for the same partner/company/currency are considered, and
        a payment already tied to this contract's unit is preferred over an
        unlinked one.  Reconcile() applies the available amount, so a larger
        advance can pay several installments.
        """
        Payment = self.env['account.payment']
        for line in self.filtered('invoice_id'):
            invoice = line.invoice_id
            if invoice.state != 'posted' or invoice.payment_state in ('paid', 'in_payment', 'reversed'):
                continue
            inv_recv = invoice.line_ids.filtered(
                lambda l: l.account_id.account_type == 'asset_receivable' and not l.reconciled)
            if not inv_recv:
                continue
            payments = Payment.search([
                ('partner_id', '=', invoice.partner_id.id),
                ('payment_type', '=', 'inbound'),
                ('state', 'in', ('paid', 'in_process')),
                ('company_id', '=', invoice.company_id.id),
                ('currency_id', '=', invoice.currency_id.id),
            ])
            unit = line.contract_id.property_id
            preferred = payments.filtered(
                lambda p: (p.property_id and p.property_id == unit)
                or (p.manual_property_id and p.manual_property_id == unit))
            if not preferred:
                preferred = payments.filtered(
                    lambda p: not p.property_id and not p.manual_property_id)
            for payment in preferred:
                pay_recv = payment.move_id.line_ids.filtered(
                    lambda l: l.account_id.account_type == 'asset_receivable' and not l.reconciled)
                if not pay_recv:
                    continue
                (inv_recv | pay_recv).reconcile()
                invoice.invalidate_recordset()
                inv_recv = invoice.line_ids.filtered(
                    lambda l: l.account_id.account_type == 'asset_receivable' and not l.reconciled)
                if not inv_recv or invoice.payment_state in ('paid', 'in_payment'):
                    break

    @api.model
    def _cron_generate_due_invoices(self, days_before=5):
        """Generate invoices for installments due within ``days_before`` days.

        This is the 5-day early-billing automation that was missing from the
        deployed module. Past-due lines are intentionally not back-billed here
        (the one-off backfill below handles the existing arrears); cancelled
        invoices are re-issued because ``_generate_invoices`` now replaces them.
        """
        today = fields.Date.context_today(self)
        limit = today + timedelta(days=days_before)
        lines = self.search([
            '|', ('invoice_id', '=', False), ('invoice_id.state', '=', 'cancel'),
            ('state', '!=', 'cancelled'),
            ('due_date', '!=', False),
            ('due_date', '>=', today),
            ('due_date', '<=', limit),
            ('contract_id.state', 'in', SOON_STATES),
        ])
        if lines:
            lines._generate_invoices(post=True)
            lines._apply_open_advances()
        return True

    @api.model
    def _backfill_due_invoices(self, contract_ids=None):
        """One-off: invoice every already-due, uninvoiced installment.

        Used to make the plan overdue and the invoice aging buckets agree.
        It is idempotent and does not touch lines that already have a live
        invoice (cancelled invoices are re-issued).
        """
        today = fields.Date.context_today(self)
        domain = [
            '|', ('invoice_id', '=', False), ('invoice_id.state', '=', 'cancel'),
            ('state', '!=', 'cancelled'),
            ('due_date', '!=', False),
            ('due_date', '<=', today),
            ('contract_id.state', 'in', SOON_STATES),
        ]
        if contract_ids:
            domain.append(('contract_id', 'in', contract_ids))
        lines = self.search(domain)
        if lines:
            lines._generate_invoices(post=True)
            lines._apply_open_advances()
        return len(lines)

    def _get_invoice_product(self):
        product = self.env['product.product'].search([
            ('default_code', '=', 'INSTALLMENT'),
            ('company_id', 'in', [False, self.env.company.id]),
        ], limit=1)
        if product:
            return product
        fallback = self.env.ref(
            'sgc_offplan_rental_property_management.property_product_1',
            raise_if_not_found=False,
        )
        return fallback if fallback and fallback.exists() else None

    def action_view_invoice(self):
        self.ensure_one()
        if not self.invoice_id:
            raise UserError(_('No invoice has been generated for this installment yet.'))
        return {
            'type': 'ir.actions.act_window',
            'name': _('Installment Invoice'),
            'res_model': 'account.move',
            'view_mode': 'form',
            'res_id': self.invoice_id.id,
        }

    def action_mark_paid(self):
        return self.action_generate_invoice()

    def action_mark_overdue(self):
        return True
