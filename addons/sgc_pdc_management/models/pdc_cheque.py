import logging
from datetime import timedelta

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain

_logger = logging.getLogger(__name__)

PARAM_UPCOMING_DAYS = 'sgc_pdc.upcoming_days'
PARAM_EXTRA_EMAILS = 'sgc_pdc.extra_notify_emails'
DEFAULT_UPCOMING_DAYS = 7
CRON_COMMIT_EVERY = 20
# Set only by the workflow buttons and the PGRE import: never typed, never written over RPC.
WORKFLOW_FIELDS = {'state', 'pgre_id', 'payment_id', 'register_move_id', 'clear_move_id', 'reverse_move_id'}
# On a cheque mirrored from PGRE these belong to PGRE: only the import writes them.
MIRROR_FIELDS = WORKFLOW_FIELDS | {
    'direction', 'partner_id', 'partner_type', 'counterpart_account_id', 'cheque_number', 'bank_name', 'received_date', 'cheque_date', 'amount',
    'currency_id', 'company_id', 'journal_id', 'installment_id', 'sale_contract_id', 'tenancy_id',
    'rent_invoice_id', 'property_id', 'invoice_id', 'extra_invoice_ids', 'batch_id', 'deposit_date', 'clear_date', 'bounce_date',
    'returned_date', 'bounce_reason'}
# Once a payment or holding entry exists these are what was posted: changing them would clear a different figure.
POSTED_FIELDS = {'direction', 'partner_id', 'partner_type', 'counterpart_account_id', 'amount', 'currency_id',
                 'company_id'}


class SgcPdcCheque(models.Model):
    _name = 'sgc.pdc.cheque'
    _description = 'Post-Dated Cheque'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'sgc.pdc.receipt.mixin']
    _order = 'cheque_date, id'
    _check_company_auto = True

    _amount_positive = models.Constraint(
        'CHECK(amount > 0)', 'The cheque amount must be greater than zero.')
    _cheque_unique = models.Constraint(
        'UNIQUE(cheque_number, bank_name, partner_id, company_id)',
        'This cheque number is already registered for the same bank and party.')
    _pgre_id_unique = models.UniqueIndex('(pgre_id) WHERE pgre_id <> 0')

    name = fields.Char(string='Reference', copy=False, readonly=True, default='New', index=True)
    direction = fields.Selection([
        ('inbound', 'Received'),
        ('outbound', 'Issued'),
    ], string='Direction', required=True, default='inbound', tracking=True)
    # Any party: buyer, tenant, broker, vendor, contractor, landlord. The role picks the ledger the cheque settles.
    partner_type = fields.Selection([
        ('customer', 'Customer'),
        ('supplier', 'Vendor / Broker'),
    ], string='Party Role', compute='_compute_partner_type', store=True, readonly=False, precompute=True,
        required=True, tracking=True,
        help="The party's ledger the cheque settles: customer receivable or vendor payable. Follows the "
             "direction, or the linked invoice; change it for a refund cheque issued to a buyer or a cheque received from a vendor.")
    counterpart_account_id = fields.Many2one(
        'account.account', string='Book Against', check_company=True, tracking=True,
        domain="[('account_type', 'not in', ('off_balance', 'asset_cash'))]",
        help="Leave empty to book against the party's receivable or payable. Set an account for a cheque "
             "outside the party ledgers: deposits, government fees, loans, advances, expenses.")
    state = fields.Selection([
        ('draft', 'Draft'),
        ('registered', 'In Hand'),
        ('deposited', 'Deposited'),
        ('cleared', 'Cleared'),
        ('bounced', 'Bounced'),
        ('returned', 'Returned'),
        ('cancelled', 'Cancelled'),
    ], string='Status', default='draft', required=True, copy=False, tracking=True, index=True)

    partner_id = fields.Many2one('res.partner', string='Party', required=True, tracking=True)
    cheque_number = fields.Char(string='Cheque No.', required=True, tracking=True)
    bank_name = fields.Char(string='Drawee Bank', tracking=True)
    received_date = fields.Date(
        string='Received / Issued On', default=fields.Date.context_today, tracking=True,
        help='Date the cheque was received from the customer (receivable) or '
             'handed to the vendor (payable).')
    cheque_date = fields.Date(string='Maturity Date', required=True, tracking=True, index=True)
    amount = fields.Monetary(string='Amount', currency_field='currency_id', required=True,
                             tracking=True)
    currency_id = fields.Many2one('res.currency', string='Currency', required=True,
                                  default=lambda self: self.env.company.currency_id)
    company_id = fields.Many2one('res.company', string='Company', required=True,
                                 default=lambda self: self.env.company, index=True)
    journal_id = fields.Many2one(
        'account.journal', string='Bank Journal', check_company=True,
        domain="[('type', 'in', ('bank', 'cash')), ('company_id', '=', company_id)]",
        help='Journal used when the cheque is cleared (payment is posted here).')
    user_id = fields.Many2one('res.users', string='Responsible', default=lambda self: self.env.user,
                              tracking=True)

    # --- Integration with property management / accounting ---
    installment_id = fields.Many2one(
        'sale.contract.installment', string='Sale Installment', index=True,
        ondelete='set null', tracking=True)
    sale_contract_id = fields.Many2one('sale.contract', string='Sale Contract', index=True,
                                       ondelete='set null')
    tenancy_id = fields.Many2one('tenancy.details', string='Tenancy', index=True,
                                 ondelete='set null', tracking=True)
    rent_invoice_id = fields.Many2one('rent.invoice', string='Rent Invoice', index=True,
                                      ondelete='set null', tracking=True)
    property_id = fields.Many2one('property.details', string='Property', index=True,
                                  ondelete='set null')
    invoice_id = fields.Many2one(
        'account.move', string='Invoice / Bill', check_company=True, ondelete='set null',
        domain="[('move_type', 'in', ('out_invoice', 'in_invoice', 'out_refund', 'in_refund')),"
               " ('state', '=', 'posted')]",
        help='If set, clearing the cheque registers the payment against this invoice.')
    extra_invoice_ids = fields.Many2many(
        'account.move', 'sgc_pdc_cheque_extra_invoice_rel', 'cheque_id', 'move_id',
        string='Further Invoices / Bills', check_company=True,
        domain="[('move_type', 'in', ('out_invoice', 'in_invoice', 'out_refund', 'in_refund')),"
               " ('state', '=', 'posted'), ('id', '!=', invoice_id)]",
        help='One cheque for several bills of the same party: clearing pays them together, oldest due first.')
    payment_id = fields.Many2one('account.payment', string='Payment', readonly=True, copy=False,
                                 ondelete='set null')
    payment_state = fields.Selection(related='payment_id.state', string='Payment Status')
    register_move_id = fields.Many2one(
        'account.move', string='Holding Entry', readonly=True, copy=False, ondelete='set null',
        help='Entry that moved the cheque into the PDC holding account when it was registered.')
    clear_move_id = fields.Many2one(
        'account.move', string='Clearing Entry', readonly=True, copy=False, ondelete='set null',
        help='Entry that moved the cheque from the PDC holding account to the bank when it cleared.')
    reverse_move_id = fields.Many2one(
        'account.move', string='Reversal Entry', readonly=True, copy=False, ondelete='set null',
        help='Reversal of the holding entry, dated on the day the cheque bounced, was returned or cancelled.')
    holding_account_id = fields.Many2one(
        'account.account', string='PDC Holding Account', compute='_compute_holding_account_id')
    move_count = fields.Integer(string='Entries', compute='_compute_move_count')
    batch_id = fields.Many2one('sgc.pdc.batch', string='Batch', index=True, ondelete='set null',
                               check_company=True, tracking=True)
    deposit_id = fields.Many2one('sgc.pdc.deposit', string='Deposit Slip', index=True, readonly=True,
                                 copy=False, ondelete='set null', check_company=True)
    memo = fields.Char(string='Memo / Purpose')
    pgre_id = fields.Integer(
        string='PGRE Cheque ID', readonly=True, copy=False, index=True,
        help='Set on cheques mirrored from PGRE. PGRE posts their accounting, so Odoo only monitors them.')
    is_mirror = fields.Boolean(string='Mirrored from PGRE', compute='_compute_is_mirror', store=True)

    deposit_date = fields.Date(string='Deposited On', readonly=True, copy=False, tracking=True)
    clear_date = fields.Date(string='Cleared On', readonly=True, copy=False, tracking=True)
    bounce_date = fields.Date(string='Bounced On', readonly=True, copy=False, tracking=True)
    returned_date = fields.Date(string='Returned On', readonly=True, copy=False, tracking=True)
    bounce_reason = fields.Text(string='Bounce Reason', readonly=True, copy=False)
    notes = fields.Text(string='Notes')

    days_to_maturity = fields.Integer(string='Days to Maturity', compute='_compute_days_to_maturity')
    maturity_status = fields.Selection([
        ('upcoming', 'Upcoming'),
        ('matured', 'Matured'),
        ('na', 'N/A'),
    ], string='Maturity', compute='_compute_days_to_maturity',
        search='_search_maturity_status')

    upcoming_notified = fields.Boolean(copy=False, readonly=True)
    matured_notified = fields.Boolean(copy=False, readonly=True)

    # ------------------------------------------------------------------
    # Computes / constraints / onchanges
    # ------------------------------------------------------------------
    @api.depends('direction', 'company_id', 'payment_id')
    def _compute_holding_account_id(self):
        for rec in self:
            rec.holding_account_id = (rec.register_move_id and rec.payment_id.outstanding_account_id)                 or rec._company_holding_account()

    @api.depends('register_move_id', 'clear_move_id', 'reverse_move_id', 'payment_id')
    def _compute_move_count(self):
        for rec in self:
            rec.move_count = len(rec._moves())

    @api.depends('pgre_id')
    def _compute_is_mirror(self):
        for rec in self:
            rec.is_mirror = bool(rec.pgre_id)

    def _moves(self):
        self.ensure_one()
        return self.register_move_id | self.clear_move_id | self.reverse_move_id | self.payment_id.move_id

    @api.depends('cheque_date', 'state')
    def _compute_days_to_maturity(self):
        today = fields.Date.context_today(self)
        for rec in self:
            if rec.cheque_date:
                rec.days_to_maturity = (rec.cheque_date - today).days
            else:
                rec.days_to_maturity = 0
            if rec.state in ('registered', 'deposited') and rec.cheque_date:
                rec.maturity_status = 'matured' if rec.cheque_date <= today else 'upcoming'
            else:
                rec.maturity_status = 'na'

    def _search_maturity_status(self, operator, value):
        if operator not in ('=', '!=', 'in', 'not in'):
            raise UserError(_('Unsupported operator for Maturity.'))
        values = [value] if isinstance(value, str) or not value or not hasattr(value, '__iter__') \
            else list(value)
        today = fields.Date.context_today(self)
        open_states = ('registered', 'deposited')
        parts = {
            'matured': [('state', 'in', open_states), ('cheque_date', '<=', today)],
            'upcoming': [('state', 'in', open_states), ('cheque_date', '>', today)],
            'na': ['|', ('state', 'not in', open_states), ('cheque_date', '=', False)],
        }
        wanted = [Domain(parts[v]) for v in values if v in parts]
        domain = Domain.OR(wanted) if wanted else Domain.FALSE
        return ~domain if operator in ('!=', 'not in') else domain

    @api.onchange('installment_id')
    def _onchange_installment_id(self):
        inst = self.installment_id
        if not inst:
            return
        contract = inst.contract_id
        self.direction = 'inbound'
        self.company_id = self._receivable_company(inst)
        self.sale_contract_id = contract
        self.property_id = contract.property_id
        self.partner_id = contract.buyer_id
        self.invoice_id = inst.invoice_id if inst.invoice_id.state == 'posted' else False
        self.cheque_date = inst.due_date
        self.amount = inst.amount
        self.tenancy_id = False
        self.rent_invoice_id = False

    @api.model
    def _receivable_company(self, inst):
        """The company whose books carry the instalment's receivable: the invoice's company, else the
        project's owning legal entity (sgc_legal_entity), else the contract's company."""
        if inst.invoice_id:
            return inst.invoice_id.company_id
        project = inst.contract_id.property_id.project_id
        if project and hasattr(project, '_legal_company'):
            return project._legal_company()
        return inst.contract_id.company_id or self.env.company

    @api.onchange('tenancy_id')
    def _onchange_tenancy_id(self):
        ten = self.tenancy_id
        if not ten or self.installment_id:
            return
        self.direction = 'inbound'
        self.property_id = ten.property_id
        self.partner_id = ten.tenant_id
        if not self.amount:
            self.amount = ten.rent_amount

    @api.onchange('rent_invoice_id')
    def _onchange_rent_invoice_id(self):
        ri = self.rent_invoice_id
        if not ri:
            return
        self.direction = 'inbound'
        self.tenancy_id = ri.tenancy_id
        self.property_id = ri.tenancy_id.property_id
        self.partner_id = ri.tenant_id or ri.customer_id or ri.tenancy_id.tenant_id
        self.invoice_id = ri.invoice_id or ri.rent_invoice_id
        self.cheque_date = ri.due_date
        self.amount = ri.amount or ri.rent_amount

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------
    @api.depends('direction', 'invoice_id.move_type')
    def _compute_partner_type(self):
        for rec in self:
            move_type = rec.invoice_id.move_type or ''
            if move_type:
                rec.partner_type = 'customer' if move_type.startswith('out_') else 'supplier'
            else:
                rec.partner_type = 'customer' if rec.direction == 'inbound' else 'supplier'

    def _invoices(self):
        """Every invoice or bill this cheque settles: the main one, the further ones, else the instalment's."""
        self.ensure_one()
        return (self.invoice_id | self.extra_invoice_ids) or self.installment_id.invoice_id

    @api.constrains('partner_type', 'direction', 'invoice_id', 'extra_invoice_ids', 'payment_id', 'partner_id')
    def _check_partner_type(self):
        """The ledger booked at register is the one the invoice is settled from at clearing: they must agree."""
        for rec in self:
            if rec.extra_invoice_ids and not rec.invoice_id:
                raise ValidationError(_('Cheque %s: set the main invoice / bill before further ones.', rec.name))
            others = (rec.invoice_id | rec.extra_invoice_ids).filtered(
                lambda m: m.commercial_partner_id != rec.partner_id.commercial_partner_id)
            if rec.extra_invoice_ids and others:
                raise ValidationError(_('Cheque %(name)s: %(inv)s belongs to another party. One cheque settles the '
                                        'bills of its own party only.', name=rec.name, inv=others[0].display_name))
            if rec.extra_invoice_ids:
                # Odoo pays bills together in one payment only when these agree; otherwise it splits them into
                # full payments and ignores the cheque amount.
                ledger = ('asset_receivable', 'liability_payable')
                keys = {(m.currency_id.id, m.partner_bank_id.id, tuple(sorted(m.line_ids.filtered(
                    lambda l: l.account_id.account_type in ledger).account_id.ids)))
                    for m in rec.invoice_id | rec.extra_invoice_ids}
                if len(keys) > 1:
                    raise ValidationError(_('Cheque %s: the bills must share one currency, one bank account of the '
                                            'party and one receivable/payable account. Use one cheque per group.',
                                            rec.name))
            for inv in rec.invoice_id | rec.extra_invoice_ids:
                role = 'customer' if inv.move_type.startswith('out_') else 'supplier'
                direction = 'inbound' if inv.move_type in ('out_invoice', 'in_refund') else 'outbound'
                if rec.partner_type != role or rec.direction != direction:
                    raise ValidationError(_('Cheque %(name)s: %(inv)s is settled by a %(dir)s cheque of a %(role)s.',
                                            name=rec.name, inv=inv.display_name,
                                            dir=dict(rec._fields['direction'].selection)[direction].lower(),
                                            role=dict(rec._fields['partner_type'].selection)[role].lower()))
            if rec.payment_id and not rec.pgre_id and rec.payment_id.partner_type != rec.partner_type:
                raise ValidationError(_('Cheque %s is already booked for the other ledger: reset it to draft first.',
                                        rec.name))

    @api.constrains('counterpart_account_id', 'invoice_id', 'extra_invoice_ids', 'installment_id', 'journal_id')
    def _check_counterpart_account(self):
        for rec in self:
            acc = rec.counterpart_account_id
            if not acc:
                continue
            if rec.invoice_id or rec.extra_invoice_ids or rec.installment_id:
                raise ValidationError(_('Cheque %s: either settle an invoice or book against an account, not both.',
                                        rec.name))
            journals = self.env['account.journal'].search([('type', 'in', ('bank', 'cash')),
                                                           ('company_id', '=', rec.company_id.id)]) | rec.journal_id
            money = rec.company_id.pdc_receivable_account_id | rec.company_id.pdc_payable_account_id                 | journals.default_account_id                 | (journals.inbound_payment_method_line_ids | journals.outbound_payment_method_line_ids).payment_account_id
            if acc.account_type == 'asset_cash' or acc in money:
                raise ValidationError(_('Cheque %(name)s: %(acc)s is a bank, outstanding or PDC holding account. '
                                        'Book the cheque against what it pays for.', name=rec.name, acc=acc.display_name))

    def _payment_vals(self):
        """Party side of a payment not raised from an invoice: the chosen role, or the chosen account."""
        vals = {'partner_type': self.partner_type}
        if self.counterpart_account_id:
            vals['destination_account_id'] = self.counterpart_account_id.id
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        ctx = self.env.context
        for vals in vals_list:
            if not ctx.get('sgc_pdc_import') and any(vals.get(f) for f in WORKFLOW_FIELDS - {'state'}) \
                    or vals.get('state', 'draft') != 'draft' and not (ctx.get('sgc_pdc_import') or ctx.get('sgc_pdc_workflow')):
                raise UserError(_('A new cheque starts as draft; status and accounting links come from the buttons.'))
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('sgc.pdc.cheque') or 'New'
            # Keep the denormalised links consistent when only the leaf was given.
            if vals.get('installment_id') and not vals.get('sale_contract_id'):
                inst = self.env['sale.contract.installment'].browse(vals['installment_id'])
                vals['sale_contract_id'] = inst.contract_id.id
                vals.setdefault('property_id', inst.contract_id.property_id.id)
        return super().create(vals_list)

    def write(self, vals):
        ctx = self.env.context
        if not ctx.get('sgc_pdc_import'):
            if WORKFLOW_FIELDS & set(vals) and not ctx.get('sgc_pdc_workflow'):
                raise UserError(_('Status and accounting links change only through the cheque buttons.'))
            if MIRROR_FIELDS & set(vals) and self.filtered('pgre_id'):
                raise UserError(_('Cheques mirrored from PGRE are changed in PGRE; the import updates them.'))
            if POSTED_FIELDS & set(vals) and self.filtered(lambda c: c.payment_id or c.register_move_id):
                raise UserError(_('This cheque is already booked: reset it to draft to change the party, its role, the account, amount or company.'))
        # a new date or amount re-arms the alerts, but only where the value really changed (the import rewrites both)
        watch = [f for f in ('cheque_date', 'amount') if f in vals and 'upcoming_notified' not in vals]
        before = {r.id: [r[f] for f in watch] for r in self} if watch else {}
        res = super().write(vals)
        moved = self.filtered(lambda r: r.id in before and [r[f] for f in watch] != before[r.id])
        if moved:
            super(SgcPdcCheque, moved).write({'upcoming_notified': False, 'matured_notified': False})
        return res

    def unlink(self):
        if any(rec.state not in ('draft', 'cancelled') for rec in self):
            raise UserError(_('Only draft or cancelled cheques can be deleted.'))
        return super().unlink()

    # ------------------------------------------------------------------
    # Workflow
    # ------------------------------------------------------------------
    def _check_state(self, allowed):
        for rec in self:
            if rec.state not in allowed:
                raise UserError(_('Cheque %(name)s cannot do this from status "%(state)s".',
                                  name=rec.name,
                                  state=dict(rec._fields['state'].selection).get(rec.state)))

    def _wf(self):
        return self.with_context(sgc_pdc_workflow=True)

    def _check_not_mirror(self):
        mirrored = self.filtered('pgre_id')
        if mirrored:
            raise UserError(_('Cheque %s is mirrored from PGRE. PGRE posts its accounting and status: '
                              'change it in PGRE, the next import updates it here.', mirrored[0].name))

    def action_register(self):
        """Draft -> In Hand. With a PDC holding account set on the company, the cheque is posted into it
        (a payment through the journal's "PDC" method) so the books show the cheques in hand / issued."""
        self._check_state(('draft',))
        self._check_not_mirror()
        for rec in self:
            vals = {'state': 'registered'}
            account = rec._company_holding_account()
            if account:
                if not rec.journal_id:
                    raise UserError(_('Select the bank journal before registering cheque %s.', rec.name))
                payment = rec._create_holding_payment(account)
                vals.update(payment_id=payment.id, register_move_id=payment.move_id.id)
            rec._wf().write(vals)

    def action_deposit(self, deposit_date=None):
        self._check_state(('registered',))
        self._check_not_mirror()
        for rec in self:
            if rec.direction == 'inbound' and not rec.journal_id:
                raise UserError(_('Select the bank journal before depositing cheque %s.', rec.name))
        self._wf().write({'state': 'deposited', 'deposit_date': deposit_date or fields.Date.context_today(self)})

    def action_clear(self):
        """Mark as cleared. Holding mode: move the amount from the PDC account to the bank and settle the
        invoice. Otherwise: book the payment now (against the invoice when linked)."""
        self._check_state(('registered', 'deposited'))
        self._check_not_mirror()
        for rec in self:
            if not rec.journal_id:
                raise UserError(_('Select the bank journal before clearing cheque %s.', rec.name))
            vals = {'state': 'cleared', 'clear_date': fields.Date.context_today(rec)}
            if rec.register_move_id:
                done = rec._post_clearing()
                vals['clear_move_id'] = done.id
                rec._settle_invoice()
            else:
                done = rec._create_payment()
                vals['payment_id'] = done.id if done else False
            rec._wf().write(vals)
            rec.message_post(body=_('Cheque cleared: %s', done.display_name if done else '-'))

    def action_bounce(self):
        self._check_state(('registered', 'deposited'))
        self._check_not_mirror()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Bounce Cheque'),
            'res_model': 'sgc.pdc.bounce.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_cheque_id': self.id},
        }

    def _do_bounce(self, reason):
        self._check_state(('registered', 'deposited'))
        self._check_not_mirror()
        self._undo_holding()
        for rec in self:
            rec._wf().write({'state': 'bounced', 'bounce_reason': reason,
                       'bounce_date': fields.Date.context_today(rec)})
            rec.message_post(body=_('Cheque bounced. Reason: %s', reason or '-'))
            if rec.user_id:
                rec.activity_schedule(
                    'mail.mail_activity_data_todo', user_id=rec.user_id.id,
                    summary=_('Follow up bounced cheque %s', rec.name),
                    note=_('Contact %(party)s for a replacement cheque or payment.',
                           party=rec.partner_id.display_name))

    def action_return(self):
        self._check_state(('registered', 'bounced'))
        self._check_not_mirror()
        self._undo_holding()
        self._wf().write({'state': 'returned', 'returned_date': fields.Date.context_today(self)})

    def action_cancel(self):
        self._check_state(('draft', 'registered', 'bounced', 'returned'))
        self._check_not_mirror()
        self._undo_holding()
        self._wf().write({'state': 'cancelled'})

    def action_reset_draft(self):
        self._check_state(('cancelled', 'bounced', 'returned'))
        self._check_not_mirror()
        self._wf().write({'state': 'draft', 'bounce_reason': False, 'bounce_date': False,
                    'returned_date': False, 'deposit_date': False, 'clear_date': False,
                    'deposit_id': False, 'payment_id': False, 'register_move_id': False,
                    'clear_move_id': False, 'reverse_move_id': False,
                    'upcoming_notified': False, 'matured_notified': False})

    def action_print_receipt(self):
        return self.env.ref('sgc_pdc_management.action_report_pdc_receipt').report_action(self)

    def action_print_cheque(self):
        if self.filtered(lambda c: c.direction != 'outbound'):
            raise UserError(_('Only issued (payable) cheques are printed on a cheque leaf.'))
        return self.env.ref('sgc_pdc_management.action_report_pdc_cheque_print').report_action(self)

    def action_open_invoice(self):
        self.ensure_one()
        invoices = self.invoice_id | self.extra_invoice_ids
        if not invoices:
            raise UserError(_('No invoice linked.'))
        return invoices._get_records_action(name=_('Invoices / Bills'))

    def action_open_payment(self):
        self.ensure_one()
        if not self.payment_id:
            raise UserError(_('No payment yet.'))
        return self.payment_id._get_records_action()

    def action_open_moves(self):
        self.ensure_one()
        return self._moves()._get_records_action(name=_('Cheque Entries'))

    def action_email_receipts(self):
        template = self.env.ref('sgc_pdc_management.mail_template_pdc_receipt')
        return self.filtered(lambda c: c.state in ('registered', 'deposited', 'cleared'))._sgc_email_receipts(template)

    # ------------------------------------------------------------------
    # Accounting
    # ------------------------------------------------------------------
    def _company_holding_account(self):
        self.ensure_one()
        company = self.company_id
        return company.pdc_receivable_account_id if self.direction == 'inbound' else company.pdc_payable_account_id

    def _memo(self):
        return self.memo or _('PDC %(name)s - cheque %(no)s', name=self.name, no=self.cheque_number)

    def _pdc_method_line(self, account):
        """The journal's payment method line that posts to the PDC holding account; added on first use."""
        inbound = self.direction == 'inbound'
        journal = self.journal_id
        lines = journal.inbound_payment_method_line_ids if inbound else journal.outbound_payment_method_line_ids
        line = lines.filtered(lambda l: l.payment_account_id == account)[:1]
        if not line:
            method = self.env['account.payment.method'].search(
                [('code', '=', 'manual'), ('payment_type', '=', 'inbound' if inbound else 'outbound')], limit=1)
            line = self.env['account.payment.method.line'].sudo().create({
                'name': _('PDC'), 'payment_method_id': method.id, 'journal_id': journal.id,
                'payment_account_id': account.id})
        return line

    def _create_holding_payment(self, account):
        self.ensure_one()
        if not account.reconcile:
            raise UserError(_('The PDC holding account %s must allow reconciliation.', account.display_name))
        inbound = self.direction == 'inbound'
        payment = self.env['account.payment'].create({
            'payment_type': 'inbound' if inbound else 'outbound',
            **self._payment_vals(),
            'partner_id': self.partner_id.id,
            'amount': self.amount,
            'currency_id': self.currency_id.id,
            'journal_id': self.journal_id.id,
            'payment_method_line_id': self._pdc_method_line(account).id,
            'date': self.received_date or fields.Date.context_today(self),
            'memo': self._memo(),
            'company_id': self.company_id.id,
            'sgc_pdc_holding': True,
        })
        payment.action_post()
        return payment

    def _clearing_account(self, holding):
        """Where cleared money lands: the journal's outstanding account, matched later by the bank
        reconciliation. Never the bank account itself: the statement line would book it a second time."""
        journal = self.journal_id
        lines = journal.inbound_payment_method_line_ids if self.direction == 'inbound' \
            else journal.outbound_payment_method_line_ids
        account = lines.filtered(
            lambda l: l.payment_method_id.code == 'manual' and l.payment_account_id
            and l.payment_account_id != holding)[:1].payment_account_id
        if not account:
            raise UserError(_('Set an outstanding receipts/payments account on the manual payment method of '
                              'journal %s first.', journal.display_name))
        return account

    def _post_clearing(self):
        self.ensure_one()
        holding = self.payment_id.outstanding_account_id
        if not holding:
            raise UserError(_('Cheque %s: the holding account is missing.', self.name))
        target = self._clearing_account(holding)
        date = fields.Date.context_today(self)
        company = self.company_id
        balance = self.currency_id._convert(self.amount, company.currency_id, company, date)
        sign = 1 if self.direction == 'inbound' else -1
        memo = self._memo()

        def line(account, s):
            return Command.create({
                'name': memo, 'account_id': account.id, 'partner_id': self.partner_id.id,
                'debit': balance if s > 0 else 0.0, 'credit': balance if s < 0 else 0.0,
                'amount_currency': s * self.amount, 'currency_id': self.currency_id.id})

        move = self.env['account.move'].create({
            'move_type': 'entry', 'journal_id': self.journal_id.id, 'date': date, 'ref': memo,
            'company_id': company.id, 'line_ids': [line(target, sign), line(holding, -sign)]})
        move.action_post()
        (move.line_ids | self.register_move_id.line_ids).filtered(
            lambda l: l.account_id == holding and not l.reconciled).with_context(sgc_pdc_settle=True).reconcile()
        return move

    def _settle_invoice(self):
        """Holding mode settles the invoice only once the money is in: reconcile the holding payment's
        receivable/payable line with the invoice (or the instalment's invoice, raised later by its schedule)."""
        self.ensure_one()
        inv = self._invoices().filtered(lambda m: m.state == 'posted' and m.payment_state not in ('paid', 'reversed'))
        if not inv:
            return
        types = ('asset_receivable', 'liability_payable')
        # Odoo reconciles the oldest due line first, so a short cheque leaves the newest bill open.
        inv_lines = inv.line_ids.filtered(lambda l: l.account_id.account_type in types and not l.reconciled)
        pay_lines = self.register_move_id.line_ids.filtered(
            lambda l: l.account_id in inv_lines.account_id and not l.reconciled)
        if pay_lines:
            (inv_lines.filtered(lambda l: l.account_id in pay_lines.account_id) | pay_lines).with_context(
                sgc_pdc_settle=True).reconcile()
            if not self.invoice_id and len(inv) == 1 and inv.company_id == self.company_id:
                self.invoice_id = inv

    def _undo_holding(self):
        """A cheque that leaves the books before clearing (bounced, returned, cancelled): its holding entry is
        reversed on that day (closed periods stay untouched) and the payment is marked rejected."""
        today = fields.Date.context_today(self)
        for rec in self.filtered(lambda c: c.register_move_id and not c.reverse_move_id):
            move = rec.register_move_id
            move.line_ids.filtered(lambda l: l.reconciled or l.matched_debit_ids or l.matched_credit_ids) \
                .with_context(sgc_pdc_settle=True).remove_move_reconcile()
            reversal = move.with_context(sgc_pdc_settle=True)._reverse_moves(
                [{'date': today, 'ref': _('Reversal of %(move)s: cheque %(name)s', move=move.name, name=rec.name)}],
                cancel=True)
            if rec.payment_id and rec.payment_id.state != 'canceled':
                rec.payment_id.action_reject()
            rec._wf().write({'reverse_move_id': reversal.id})
            rec.message_post(body=_('Holding entry reversed by %s.', reversal.display_name))

    def _create_payment(self):
        self.ensure_one()
        inv = self._invoices().filtered(lambda m: m.state == 'posted' and m.amount_residual > 0
                                        and m.payment_state not in ('paid', 'in_payment', 'reversed'))
        today = fields.Date.context_today(self)
        memo = self._memo()
        if inv:
            wizard = self.env['account.payment.register'].with_context(
                active_model='account.move', active_ids=inv.ids).create({
                    'group_payment': True,
                    'journal_id': self.journal_id.id,
                    'amount': self.amount,
                    'currency_id': self.currency_id.id,
                    'payment_date': today,
                    'communication': memo,
                })
            if not wizard.can_edit_wizard:      # Odoo would pay each group in full, not the cheque amount
                raise UserError(_('Cheque %s: these bills cannot be paid in one payment. Use one cheque per bill '
                                  'group (same currency, bank account and receivable/payable account).', self.name))
            if not self.invoice_id and len(inv) == 1:
                self.invoice_id = inv
            return wizard._create_payments()[:1]
        payment = self.env['account.payment'].create({
            'payment_type': 'inbound' if self.direction == 'inbound' else 'outbound',
            **self._payment_vals(),
            'partner_id': self.partner_id.id,
            'amount': self.amount,
            'currency_id': self.currency_id.id,
            'journal_id': self.journal_id.id,
            'date': today,
            'memo': memo,
            'company_id': self.company_id.id,
        })
        payment.action_post()
        return payment

    # ------------------------------------------------------------------
    # Notifications (cron)
    # ------------------------------------------------------------------
    @api.model
    def _get_upcoming_days(self):
        raw = self.env['ir.config_parameter'].sudo().get_param(PARAM_UPCOMING_DAYS)
        try:
            return max(int(raw), 0) if raw is not False and raw != '' else DEFAULT_UPCOMING_DAYS
        except (TypeError, ValueError):
            return DEFAULT_UPCOMING_DAYS

    @api.model
    def _get_extra_emails(self):
        raw = self.env['ir.config_parameter'].sudo().get_param(PARAM_EXTRA_EMAILS) or ''
        return [e.strip() for e in raw.replace(';', ',').split(',') if e.strip()]

    @api.model
    def _cron_progress(self, processed=0, remaining=None):
        """Commit progress inside a real cron run only (Odoo's own convention). Returns the seconds left
        in the run, 0 meaning "stop, the scheduler will call us again"."""
        if not self.env.context.get('cron_id'):
            return float('inf')
        return self.env['ir.cron']._commit_progress(processed, remaining=remaining)

    @api.model
    def _cron_notify_cheques(self):
        """Daily job. Works in batches and commits as it goes so a large backlog never hits the cron
        time limit: the scheduler runs it again for whatever is left."""
        today = fields.Date.context_today(self)
        horizon = today + timedelta(days=self._get_upcoming_days())
        base = [('state', 'in', ('registered', 'deposited'))]
        upcoming = self.search(base + [
            ('cheque_date', '>', today), ('cheque_date', '<=', horizon),
            ('upcoming_notified', '=', False)], order='cheque_date, id')
        matured = self.search(base + [
            ('cheque_date', '<=', today), ('matured_notified', '=', False)], order='cheque_date, id')
        jobs = [(rec, 'sgc_pdc_management.mail_template_pdc_matured', 'matured_notified', _('Matured cheque'))
                for rec in matured]
        jobs += [(rec, 'sgc_pdc_management.mail_template_pdc_upcoming', 'upcoming_notified', _('Upcoming cheque'))
                 for rec in upcoming]
        extra = self._get_extra_emails()
        templates = {}
        if not self._cron_progress(remaining=len(jobs)):
            return True                                   # no time left in this run, continue next time
        done = pending = 0
        for rec, xmlid, flag, summary in jobs:
            template = templates.setdefault(xmlid, self.env.ref(xmlid, raise_if_not_found=False))
            try:
                with self.env.cr.savepoint():
                    rec._notify_one(template, extra, flag, summary)
                done += 1
            except Exception:  # one bad record must not stop the run
                _logger.exception('PDC notification failed for %s', rec.display_name)
            pending += 1
            if pending >= CRON_COMMIT_EVERY:                # committing is costly: do it in chunks
                if not self._cron_progress(pending):
                    _logger.info('PDC notifications out of time; the scheduler will continue.')
                    pending = 0
                    break
                pending = 0
        if pending:
            self._cron_progress(pending)
        _logger.info('PDC notifications sent: %s of %s', done, len(jobs))
        return True

    def _notify_one(self, template, extra_emails, flag_field, summary):
        self.ensure_one()
        user = self.user_id
        note = _('%(summary)s %(name)s: %(amount)s from/to %(party)s, maturity %(date)s.',
                 summary=summary, name=self.name, party=self.partner_id.display_name,
                 amount=self.currency_id.format(self.amount), date=self.cheque_date)
        if user:
            # Odoo inbox notification + to-do activity for the responsible user.
            self.message_post(body=note, partner_ids=user.partner_id.ids,
                              subtype_xmlid='mail.mt_note', message_type='notification')
            self.activity_schedule('mail.mail_activity_data_todo', date_deadline=self.cheque_date,
                                   user_id=user.id, summary=summary, note=note)
        if template:
            email_to = ','.join(
                ([user.email_formatted] if user.email else []) + extra_emails)
            if email_to:
                template.send_mail(self.id, force_send=False,
                                   email_values={'email_to': email_to})
        self._wf().write({flag_field: True})
