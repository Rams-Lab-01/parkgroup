# -*- coding: utf-8 -*-
# Fees charged on top of the sale price (DLD, Oqood, Admin, Registration, RAK).
#
# Kept apart from sale.contract.installment on purpose: installments are the
# price (capped at the sale price, summed by the collection %, the payment
# monitor, the statements and the portal); fees are not. Each fee gets its own
# invoice whose reference carries the fee name, so sale.contract's
# FEE_REF_KEYWORDS / total_paid_fees count it without further changes.
#
# Timing (owner rule, 8 Nov 2026):
#   standard plan  -> due 30 days after the booking (first installment) invoice is fully paid;
#                     the invoice is issued that day, due 30 days later
#   non-standard   -> fee lines carry their own date and are invoiced 7 days before it
#   RAK fee        -> at handover, whatever the plan
#
# Contracts copied from PGRE keep fee_auto off: PGRE raises their fee invoices and
# Odoo only lists them. fee_auto is off by default; tick it on contracts born in Odoo.
import logging
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

FEE_KINDS = [
    ('dld', 'DLD'),
    ('oqood', 'Oqood Charges'),
    ('admin', 'Admin Fee'),
    ('registration', 'Registration Fee'),
    ('rak', 'RAK Fee'),
]
# Lower-case text in an invoice reference -> fee kind; the named fees first, the bare 'dld' last.
FEE_REF_TO_KIND = (('admin fee', 'admin'), ('registration fee', 'registration'), ('rak fee', 'rak'),
                   ('oqood', 'oqood'), ('dld', 'dld'))
TIMINGS = [
    ('after_booking', '30 days after booking paid'),
    ('handover', 'At handover'),
    ('date', 'On a set date'),
]
DEAD_STATES = ('cancelled', 'refunded')
BOOKING_GRACE_DAYS = 30
INVOICE_LEAD_DAYS = 7


def fee_kind_from_ref(ref):
    text = (ref or '').lower()
    return next((kind for key, kind in FEE_REF_TO_KIND if key in text), False)


class PropertyProjectFee(models.Model):
    _name = 'property.project.fee'
    _description = 'Project Fee Rule'
    _order = 'project_id, sequence, id'

    project_id = fields.Many2one('property.project', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    fee_kind = fields.Selection(FEE_KINDS, string='Fee', required=True)
    amount_type = fields.Selection([('fixed', 'Fixed Amount'), ('percent', '% of Sale Price')],
                                   string='Type', required=True, default='fixed')
    value = fields.Float(string='Amount / %', required=True, digits=(16, 2))
    timing = fields.Selection([t for t in TIMINGS if t[0] != 'date'], required=True, default='after_booking',
                              help='On a non-standard plan every fee except "At handover" gets its own date instead.')
    product_id = fields.Many2one('product.product', string='Invoice Product',
                                 help='Sets the income/pass-through account and taxes of the fee invoice. '
                                      'Empty: a plain line on the sales journal default account, no tax.')


class PropertyProject(models.Model):
    _inherit = 'property.project'

    fee_rule_ids = fields.One2many('property.project.fee', 'project_id', string='Fees')


class PaymentSchedule(models.Model):
    _inherit = 'payment.schedule'

    is_standard = fields.Boolean(
        string='Standard Plan',
        help='Fees on contracts using this plan fall due 30 days after the booking invoice is fully paid. '
             'Non-standard plans carry their fees as dated lines on the schedule.')


class SaleContractFee(models.Model):
    _name = 'sale.contract.fee'
    _description = 'Sale Contract Fee'
    _order = 'contract_id, sequence, id'

    contract_id = fields.Many2one('sale.contract', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    fee_kind = fields.Selection(FEE_KINDS, string='Fee', required=True)
    amount = fields.Monetary(currency_field='currency_id', required=True)
    currency_id = fields.Many2one(related='contract_id.currency_id', store=True)
    timing = fields.Selection(TIMINGS, required=True, default='date')
    due_date = fields.Date(help='Empty until the booking is paid (30 days after) or the handover date is set.')
    product_id = fields.Many2one('product.product', string='Invoice Product')
    invoice_id = fields.Many2one('account.move', string='Invoice', ondelete='set null', index=True, copy=False)
    state = fields.Selection([
        ('waiting', 'Waiting'),
        ('pending', 'Pending'),
        ('invoiced', 'Invoiced'),
        ('partial', 'Partially Paid'),
        ('paid', 'Paid'),
        ('overdue', 'Overdue'),
        ('cancelled', 'Cancelled'),
    ], compute='_compute_state', store=True)

    @api.depends('due_date', 'invoice_id.state', 'invoice_id.payment_state')
    def _compute_state(self):
        today = fields.Date.context_today(self)
        for fee in self:
            inv = fee.invoice_id
            if inv.state == 'cancel':
                fee.state = 'cancelled'
            elif inv.state == 'posted' and inv.payment_state in ('paid', 'in_payment'):
                fee.state = 'paid'
            elif inv.state == 'posted' and inv.payment_state == 'partial':
                fee.state = 'partial'
            elif fee.due_date and fee.due_date < today:
                fee.state = 'overdue'
            elif inv:
                fee.state = 'invoiced'
            else:
                fee.state = 'pending' if fee.due_date else 'waiting'

    def _label(self):
        return dict(FEE_KINDS)[self.fee_kind]

    def _ready(self):
        """Why this fee cannot be invoiced yet, or '' when it can."""
        self.ensure_one()
        contract = self.contract_id
        if not contract.fee_auto:
            return _('Odoo does not issue fee invoices on %s (its fees come from PGRE).') % contract.display_name
        if contract.state in DEAD_STATES:
            return _('Contract %s is %s.') % (contract.display_name, contract.state)
        if not contract.buyer_id:
            return _('Contract %s has no buyer.') % contract.display_name
        if self.amount <= 0:
            return _('The %s amount is zero.') % self._label()
        if not self.due_date:
            return _('The %s line has no due date yet.') % self._label()
        if self.timing == 'after_booking' and not contract._sgc_booking_paid_date():
            return _('The booking invoice of %s is not fully paid yet.') % contract.display_name
        return ''

    def action_generate_invoice(self):
        for fee in self:
            reason = fee._ready()
            if reason:
                raise UserError(reason)
        self._generate_invoices()
        return True

    def _generate_invoices(self):
        today = fields.Date.context_today(self)
        for fee in self.filtered(lambda f: not f.invoice_id or f.invoice_id.state == 'cancel'):
            contract = fee.contract_id
            company = contract.company_id or self.env.company
            label = fee._label()
            line = {'name': '%s - %s' % (contract.display_name, label), 'quantity': 1, 'price_unit': fee.amount}
            if fee.product_id:
                # Taxes and account follow from the product inside the move's company.
                line['product_id'] = fee.product_id.id
            # The entity's own sales journal, never a parent's (owner rule: follow the PGRE journals).
            journal = self.env['account.journal'].search(
                [('company_id', '=', company.id), ('type', '=', 'sale')], order='sequence, id', limit=1)
            if not journal:
                raise UserError(_('Company %s has no sales journal.') % company.display_name)
            move = self.env['account.move'].with_company(company).create({
                'move_type': 'out_invoice',
                'journal_id': journal.id,
                'partner_id': contract.buyer_id.id,
                'invoice_date': today,
                'invoice_date_due': max(fee.due_date or today, today),
                # FEE_REF_KEYWORDS reads the reference: the label keeps it a fee for total_paid_fees.
                'ref': '%s - %s' % (contract.name, label),
                'invoice_origin': contract.name,
                'sold_id': contract.id,
                'currency_id': contract.currency_id.id,
                # No payment term: a customer's default term would replace the due date above.
                'invoice_payment_term_id': False,
                'invoice_line_ids': [(0, 0, line)],
            })
            move.action_post()
            fee.write({'invoice_id': move.id, 'due_date': move.invoice_date_due})

    @api.model
    def _cron_fee_invoices(self):
        """Daily: list PGRE-synced fee invoices on their contract, date the fees that wait on
        booking/handover, raise the invoices that are due, refresh overdue flags.
        Each contract/fee runs in its own savepoint: one bad record never blocks the rest."""
        for contract in self.env['sale.contract'].search([
                ('fee_auto', '=', False), ('property_id', '!=', False), ('state', 'not in', DEAD_STATES)]):
            try:
                with self.env.cr.savepoint():
                    contract._sgc_link_fee_invoices()
            except Exception:
                _logger.exception('Fee listing failed for contract %s', contract.id)
        today = fields.Date.context_today(self)
        fees = self.search([
            ('contract_id.fee_auto', '=', True), ('contract_id.state', 'not in', DEAD_STATES),
            ('invoice_id', '=', False),   # a cancelled fee invoice is a decision: re-issue by hand
        ])
        done = 0
        for fee in fees:
            contract = fee.contract_id
            try:
                with self.env.cr.savepoint():
                    if fee.timing == 'handover':
                        fee.due_date = contract.handover_date   # follows a moved (or cleared) handover
                    elif fee.timing == 'after_booking' and not fee.due_date:
                        paid_on = contract._sgc_booking_paid_date()
                        if paid_on:
                            fee.due_date = paid_on + timedelta(days=BOOKING_GRACE_DAYS)
                    if fee._ready():
                        continue
                    # After booking: issue at once (the 30 days are the payment term). Others: a week ahead.
                    if fee.timing == 'after_booking' or fee.due_date <= today + timedelta(days=INVOICE_LEAD_DAYS):
                        fee.with_company(contract.company_id or self.env.company)._generate_invoices()
                        done += 1
            except Exception:
                _logger.exception('Fee invoicing failed for fee %s (contract %s)', fee.id, contract.id)
        self.search([('state', 'in', ('invoiced', 'pending')), ('due_date', '<', today)])._compute_state()
        return done


class SaleContract(models.Model):
    _inherit = 'sale.contract'

    fee_ids = fields.One2many('sale.contract.fee', 'contract_id', string='Fees')
    fee_plan_standard = fields.Boolean(
        string='Standard Plan (fees 30 days after booking)',
        help='Set from the payment plan, editable. Standard: fees fall due 30 days after the booking invoice '
             'is fully paid. Off: each fee line carries its own date.')
    fee_auto = fields.Boolean(
        string='Odoo Issues Fee Invoices', default=False, copy=False,
        help='Tick on contracts born in Odoo. Off (the default, and every contract copied from PGRE): Odoo only '
             'lists the fee invoices PGRE raised and never raises its own, so no fee is billed twice.')

    @api.onchange('payment_schedule_id')
    def _onchange_fee_plan_standard(self):
        self.fee_plan_standard = self.payment_schedule_id.is_standard

    def action_generate_installments(self):
        res = super().action_generate_installments()
        if self.fee_auto:
            self.action_load_project_fees()
        return res

    def action_load_project_fees(self):
        """Put the project's fees on the schedule (once; edit the lines afterwards)."""
        for contract in self.filtered(lambda c: c.fee_auto and not c.fee_ids):
            vals = []
            for rule in contract.property_id.project_id.fee_rule_ids:
                amount = rule.value if rule.amount_type == 'fixed' else (contract.sale_price or 0.0) * rule.value / 100.0
                amount = contract.currency_id.round(amount) if contract.currency_id else amount
                if amount <= 0:
                    continue
                timing = rule.timing if (contract.fee_plan_standard or rule.timing == 'handover') else 'date'
                vals.append({
                    'contract_id': contract.id,
                    'sequence': rule.sequence,
                    'fee_kind': rule.fee_kind,
                    'amount': amount,
                    'timing': timing,
                    'due_date': {'handover': contract.handover_date, 'date': contract.contract_date}.get(timing) or False,
                    'product_id': rule.product_id.id,
                })
            self.env['sale.contract.fee'].create(vals)
        return True

    def _sgc_booking_paid_date(self):
        """The day the booking (first installment) invoice became fully paid, else False."""
        self.ensure_one()
        first = self.installment_ids.filtered(lambda l: l.state != 'cancelled').sorted(
            lambda l: (l.sequence, l.due_date or fields.Date.today()))[:1]
        inv = first.invoice_id
        if not inv or inv.state != 'posted' or inv.payment_state not in ('paid', 'in_payment'):
            return False
        return first.payment_date or inv.invoice_date

    def _sgc_link_fee_invoices(self):
        """List the unit's posted fee invoices (PGRE-synced) as fee lines; never raises an invoice.
        An invoice that names no contract is listed only on its own buyer's contract."""
        Fee = self.env['sale.contract.fee']
        for contract in self:
            buyer = contract.buyer_id.commercial_partner_id
            invoices = contract._sgc_unit_invoices().filtered(
                lambda m: fee_kind_from_ref(m.ref) and (
                    m.sold_id == contract or (not m.sold_id and m.partner_id.commercial_partner_id == buyer)))
            invoices -= Fee.search([('invoice_id', 'in', invoices.ids)]).invoice_id
            Fee.create([{
                'contract_id': contract.id,
                'sequence': 100,
                'fee_kind': fee_kind_from_ref(inv.ref),
                'amount': inv.amount_total,
                'timing': 'date',
                'due_date': inv.invoice_date_due or inv.invoice_date,
                'invoice_id': inv.id,
            } for inv in invoices])
        return True
