# -*- coding: utf-8 -*-
# Copyright 2025 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
import logging
import re
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

INSTALLMENT_NO_RE = re.compile(r'installment\s*(\d+)', re.I)


def installment_number(text):
    """The N of 'Installment N' in an installment name or an invoice reference, else None."""
    found = INSTALLMENT_NO_RE.search(text or '')
    return int(found.group(1)) if found else None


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
                line.state = 'cancelled'
                continue
            if inv and inv.state == 'posted':
                ps = inv.payment_state
                # NOTE (migration): 'in_payment' means the invoice is fully
                # settled by a posted receipt (residual 0) but the payment has
                # not yet been cleared against a bank statement. For the
                # historic-migration context the money is genuinely received and
                # matched to the installment, so it counts as paid -- the SPA
                # due date (not the bank-clearing date) drives overdue.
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

    @api.model
    def _cron_generate_due_invoices(self, days_before=7, batch_size=200):
        """Invoice installments falling due within `days_before` days, then apply the buyer's open advances.

        Window is [today, today + days_before]: older uninvoiced (migrated) installments are never back-billed.
        An installment whose invoice was cancelled is eligible again.
        """
        today = fields.Date.context_today(self)
        lines = self.search([
            ('due_date', '>=', today),
            ('due_date', '<=', today + timedelta(days=days_before)),
            ('amount', '>', 0),
            ('contract_id.state', 'in', ('signed', 'completed')),
            '|', ('invoice_id', '=', False), ('invoice_id.state', '=', 'cancel'),
        ], limit=batch_size)
        for line in lines:
            company = line.contract_id.company_id or self.env.company
            line.with_company(company)._generate_invoices(post=True)
            line.invoice_id._apply_open_advances()
        return len(lines)   # ponytail: batch_size per daily run; raise it if >200 installments fall due in a week

    def _generate_invoices(self, post=False):
        AccountMove = self.env['account.move']
        for line in self:
            if line.invoice_id and line.invoice_id.state != 'cancel':
                continue
            contract = line.contract_id
            if not contract.buyer_id:
                raise UserError(_('Cannot generate invoice for installment on contract %s - no buyer is set.') % contract.display_name)
            twin, review = line._find_twin_invoice()
            if review:
                line._flag_twin_review(review)
                continue
            if twin:
                line.invoice_id = twin
                contract.message_post(body=_('%s linked to the existing invoice %s instead of generating a duplicate.')
                                      % (line.name, twin.name))
                continue
            number = installment_number(line.name)
            if number is not None and line._obligation_busy(
                    contract.buyer_id, number, line.amount,
                    lambda env, i=line.id: any(env['sale.contract.installment'].browse(i)._find_twin_invoice())):
                _logger.info('installment %s: another transaction is deciding this obligation, skipped for now', line.id)
                continue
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
            move = AccountMove.create({
                'move_type': 'out_invoice',
                'partner_id': contract.buyer_id.id,
                'invoice_date': line.due_date or fields.Date.context_today(self),
                'invoice_origin': contract.name,
                'sold_id': contract.id,
                'currency_id': contract.currency_id.id,
                'invoice_line_ids': [(0, 0, line_vals)],
            })
            if post:
                move.action_post()
            line.invoice_id = move.id

    def _billing_companies(self):
        """Companies this contract is billed in: its own plus those of its linked and sold_id invoices.

        Migrated ledgers book the installment invoices in other legal entities than the contract's
        (2,518 of 5,069 linked invoices sit in company 65, 2,228 in 66), so the contract's own company
        alone would hide the real twins. An invoice of any other company is never a twin.
        """
        contract = self.contract_id
        invoices = contract.installment_ids.invoice_id | self.env['account.move'].sudo().search(
            [('sold_id', '=', contract.id)])
        return (contract.company_id | invoices.filtered(lambda m: m.state != 'cancel').sudo().company_id
                ) or self.env.company

    def _contract_link_verdict(self, move):
        """Whether `move` belongs to this installment's contract: yes / unlinked / other / conflict.

        sold_id and sgc_sale_contract_id are two separate contract links. Set and different
        on one invoice is a conflict: neither is trusted, a person decides.
        """
        contract = self.contract_id
        links = move.sold_id
        if 'sgc_sale_contract_id' in move._fields:
            links |= move.sgc_sale_contract_id
        if len(links) > 1:
            return 'conflict'
        if links:
            return 'yes' if links == contract else 'other'
        if move.property_id and contract.property_id and move.property_id != contract.property_id:
            return 'other'
        return 'unlinked'

    def _twin_rivals(self, number, unit):
        """Other uninvoiced installments of the same buyer that fit the same invoice equally well."""
        contract = self.contract_id
        rivals = self.sudo().search([
            ('id', '!=', self.id),
            ('contract_id.buyer_id.commercial_partner_id', '=', contract.buyer_id.commercial_partner_id.id),
            ('contract_id.state', '!=', 'cancelled'),
            ('name', 'ilike', 'installment'),
            ('amount', '=', self.amount),
            '|', ('invoice_id', '=', False), ('invoice_id.state', '=', 'cancel'),
        ])
        return rivals.filtered(lambda r: installment_number(r.name) == number
                               and (not unit or r.contract_id.property_id == unit))

    def _find_twin_invoice(self):
        """(twin, review): the one invoice that already bills this installment, or why a person must decide.

        PGRE invoices reach Odoo before the contract's own plan does, so generating blindly
        bills one installment twice (contract 559: INV/2026/00736 next to the paid
        INV/2026/00603, 498,163.13 shown overdue). A twin is a customer invoice of the same
        company, currency, buyer, installment number and amount that is not credited away,
        not another installment's invoice and not tied to another contract. It is linked
        automatically only when it is the single candidate, posted, and either tied to this
        contract or contested by no other installment of the buyer. Anything else returns a
        review reason and links nothing: equal amounts alone never make a twin.
        """
        self.ensure_one()
        contract, none = self.contract_id, self.env['account.move']
        number = installment_number(self.name)
        buyer = contract.buyer_id.commercial_partner_id
        if number is None or not buyer:
            return none, None
        currency = self.currency_id
        candidates = none.sudo().search([
            ('move_type', '=', 'out_invoice'),
            ('state', 'in', ('draft', 'posted')),
            ('company_id', 'in', self._billing_companies().ids),
            ('currency_id', '=', currency.id),
            ('commercial_partner_id', '=', buyer.id),
            ('ref', 'ilike', 'installment'),
        ])
        eligible, conflicts = none, none
        for move in candidates:
            if (installment_number(move.ref) != number or move == self.invoice_id
                    or currency.compare_amounts(move.amount_total, self.amount)
                    or move.reversal_move_ids.filtered(lambda r: r.state == 'posted')
                    or self.sudo().search_count([('invoice_id', '=', move.id)])):
                continue
            verdict = self._contract_link_verdict(move)
            if verdict == 'conflict':
                conflicts |= move
            elif verdict != 'other':
                eligible |= move
        if conflicts:
            return none, _('%s: sold_id and sgc_sale_contract_id disagree') % ', '.join(conflicts.mapped('name'))
        if len(eligible) > 1:
            return none, _('several invoices fit (%s)') % ', '.join(eligible.mapped('name'))
        if not eligible:
            return none, None
        if eligible.state != 'posted':
            return none, _('invoice %s fits but is not posted') % eligible.name
        if self._contract_link_verdict(eligible) == 'unlinked':
            rivals = self._twin_rivals(number, eligible.property_id)
            if rivals:
                return none, _('invoice %s also fits %s') % (
                    eligible.name, ', '.join(rivals.mapped('contract_id.name')))
        return eligible, None

    def _flag_twin_review(self, reason):
        """Hold this installment and say why, once, on the contract (the cron would repeat it daily)."""
        contract = self.contract_id
        body = _('%s not invoiced: possible duplicate, needs review - %s.') % (self.name, reason)
        if not any(body in (m.body or '') for m in contract.message_ids[:50]):
            contract.message_post(body=body)

    @api.model
    def _obligation_busy(self, partner, number, amount, probe):
        """True when this obligation must wait for a later run: the generator and the sync race here.

        The twin check reads this transaction's snapshot, which cannot see an invoice the other path
        committed after we started. So once the check found nothing we take a non-blocking
        per-obligation advisory lock (held to commit; a held lock means the other path is mid-way)
        and let probe(env) look again on a fresh snapshot. Either way the caller skips and the next
        run decides with an ordinary snapshot. Skipping never blocks and cannot deadlock.
        """
        key = 'installment:%s:%s:%s' % (partner.commercial_partner_id.id, number, round(amount * 100))
        self.env.cr.execute('SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0))', [key])
        if not self.env.cr.fetchone()[0]:
            return True
        self.env.flush_all()    # the fresh snapshot (or a test's shared cursor) must see our own pending writes too
        with self.env.registry.cursor() as cr:
            return bool(probe(api.Environment(cr, self.env.uid, self.env.context)))

    @api.model
    def _billing_installment(self, company, currency, partner, number, amount, unit=False):
        """Sync path: (installments, invoice) for an incoming invoice whose obligation may already be billed.

        Same identity as _find_twin_invoice seen from the other side: the buyer's installment of
        that number and amount in a live contract of the unit. One installment with a posted
        invoice is a twin (invoice returned); several installments are returned without an
        invoice, for a person to decide; none returns two empty recordsets.
        """
        none, buyer = self.env['account.move'], partner.commercial_partner_id
        if number is None or not buyer:
            return self.browse(), none
        lines = self.sudo().search([
            ('contract_id.buyer_id.commercial_partner_id', '=', buyer.id),
            ('contract_id.state', '!=', 'cancelled'),
            ('name', 'ilike', 'installment'),
            ('amount', '>=', amount - 0.005), ('amount', '<=', amount + 0.005),
        ]).filtered(lambda l: installment_number(l.name) == number and l.currency_id == currency
                    and company in l._billing_companies()
                    and (not unit or l.contract_id.property_id == unit))
        if len(lines) != 1:
            return lines, none
        invoice = lines.invoice_id
        return lines, invoice if invoice.state == 'posted' else none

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
