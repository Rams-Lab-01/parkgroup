# Review and approval before posting, and a company reference on every record.
#
# Invoices, bills, refunds and payments made in Odoo are not posted by Confirm
# (or by any code that posts them, such as the installment generator): they are
# held in draft and wait for a review, then an approval, which posts them.
#   - reviewer: group_reviewer, never the person who registered or submitted it
#   - approver: group_approver up to the CFO threshold, group_cfo above it,
#     never the person who registered, submitted or reviewed it
# Not held: PGRE-synced records (approved on PGRE, mirrored here), and the
# postings of modules that carry their own approver (PDC register, intercompany
# documents, escrow releases), which run with SKIP in their context.
from odoo import _, api, fields, models
from odoo.exceptions import UserError

SKIP = 'sgc_finance_approval_skip'
THRESHOLD_PARAM = 'sgc_finance_approval.cfo_threshold'
ENABLED_PARAM = 'sgc_finance_approval.enabled'  # 'True' turns the hold on
INVOICE_TYPES = ('out_invoice', 'out_refund', 'in_invoice', 'in_refund', 'out_receipt', 'in_receipt')
STATES = [
    ('draft', 'Draft'),
    ('to_review', 'To Review'),
    ('to_approve', 'To Approve'),
    ('approved', 'Approved'),
    ('exempt', 'Not Required'),
]


class ResCompany(models.Model):
    _inherit = 'res.company'

    sgc_short_code = fields.Char(
        'Reference Code', size=8,
        help="Printed before every accounting number of this company (PRES-INV/2026/00001), "
             "so a printout or voucher shows which company it comes from.")


class ResUsers(models.Model):
    _inherit = 'res.users'

    sgc_signature = fields.Image('Signature', max_width=600, max_height=200, copy=False,
                                 help="Printed on the invoices, bills and vouchers this user prepares, "
                                      "reviews or approves. Without one, the name is printed.")

    @property
    def SELF_READABLE_FIELDS(self):
        return super().SELF_READABLE_FIELDS + ['sgc_signature']

    @property
    def SELF_WRITEABLE_FIELDS(self):
        return super().SELF_WRITEABLE_FIELDS + ['sgc_signature']


def company_ref(record, number):
    code = record.company_id.sgc_short_code
    return '%s-%s' % (code, number) if code and number and number != '/' else (number or '')


class FinanceApprovalMixin(models.AbstractModel):
    _name = 'sgc.finance.approval.mixin'
    _description = 'Review and approval before posting'

    sgc_approval_state = fields.Selection(STATES, string='Approval', default='draft', copy=False,
                                          tracking=True, index=True)
    sgc_submitted_by_id = fields.Many2one('res.users', 'Submitted by', copy=False, readonly=True)
    sgc_submitted_on = fields.Datetime('Submitted on', copy=False, readonly=True)
    sgc_reviewed_by_id = fields.Many2one('res.users', 'Reviewed by', copy=False, readonly=True)
    sgc_reviewed_on = fields.Datetime('Reviewed on', copy=False, readonly=True)
    sgc_approved_by_id = fields.Many2one('res.users', 'Approved by', copy=False, readonly=True)
    sgc_approved_on = fields.Datetime('Approved on', copy=False, readonly=True)
    sgc_needs_cfo = fields.Boolean('Needs the CFO', compute='_compute_sgc_needs_cfo')

    # -- what each model provides ------------------------------------------
    def _sgc_in_scope(self):
        """ The records of self the approval applies to at all. """
        raise NotImplementedError

    def _sgc_amount(self):
        """ Absolute amount in company currency. """
        raise NotImplementedError

    def _sgc_post_approved(self):
        raise NotImplementedError

    # -- rules ----------------------------------------------------------------
    def _compute_sgc_needs_cfo(self):
        limit = float(self.env['ir.config_parameter'].sudo().get_param(THRESHOLD_PARAM, '100000'))
        for record in self:
            record.sgc_needs_cfo = record._sgc_amount() > limit

    def _sgc_synced_ids(self):
        if 'pgre.sync.binding' not in self.env:
            return set()
        bindings = self.env['pgre.sync.binding'].sudo().search(
            [('model', '=', self._name), ('vps_id', 'in', self.ids)])
        return set(bindings.mapped('vps_id'))

    def _sgc_held(self):
        """ The records of self that must not be posted now. Marks the others
        that are posted without approval as 'exempt'. """
        enabled = self.env['ir.config_parameter'].sudo().get_param(ENABLED_PARAM) == 'True'
        if self.env.context.get(SKIP) or not enabled:
            exempt = self._sgc_in_scope().filtered(lambda r: r.sgc_approval_state != 'approved')
            exempt.sudo().sgc_approval_state = 'exempt'
            return self.browse()
        scope = self._sgc_in_scope().filtered(lambda r: r.sgc_approval_state not in ('approved', 'exempt'))
        synced = scope._sgc_synced_ids()
        exempt = scope.filtered(lambda r: r.id in synced)
        exempt.sudo().sgc_approval_state = 'exempt'
        return scope - exempt

    def _sgc_hold(self):
        """ Submit the held records instead of posting them. """
        self.filtered(lambda r: r.sgc_approval_state == 'draft').sudo().write({
            'sgc_approval_state': 'to_review',
            'sgc_submitted_by_id': self.env.uid,
            'sgc_submitted_on': fields.Datetime.now(),
        })

    def _sgc_people(self):
        self.ensure_one()
        return self.create_uid | self.sgc_submitted_by_id

    def _sgc_reset(self):
        self.sudo().write({
            'sgc_approval_state': 'draft', 'sgc_submitted_by_id': False, 'sgc_submitted_on': False,
            'sgc_reviewed_by_id': False, 'sgc_reviewed_on': False,
            'sgc_approved_by_id': False, 'sgc_approved_on': False,
        })

    def _sgc_signoff(self):
        """ Prepared / reviewed / approved, for the printouts: the user (sudo,
        to read their signature) and the time in the printing user's zone. """
        self.ensure_one()
        rec = self.sudo()
        tz_env = self.with_context(tz=self.env.user.tz or 'Asia/Dubai')

        def stamp(dt):
            return fields.Datetime.context_timestamp(tz_env, dt).strftime('%d %b %Y %H:%M') if dt else ''
        return [
            {'label': _('Prepared by'), 'user': rec.sgc_submitted_by_id or rec.create_uid,
             'date': stamp(rec.sgc_submitted_on or rec.create_date)},
            {'label': _('Reviewed by'), 'user': rec.sgc_reviewed_by_id, 'date': stamp(rec.sgc_reviewed_on)},
            {'label': _('Approved by'), 'user': rec.sgc_approved_by_id, 'date': stamp(rec.sgc_approved_on)},
        ]

    # -- buttons --------------------------------------------------------------
    def action_sgc_review(self):
        user = self.env.user
        if not user.has_group('sgc_finance_approval.group_reviewer'):
            raise UserError(_("Only a finance reviewer can review."))
        for record in self:
            if record.sgc_approval_state != 'to_review':
                raise UserError(_("%s is not waiting for a review.", record.display_name))
            if user in record._sgc_people():
                raise UserError(_("%s was registered or submitted by you: another reviewer must review it.",
                                  record.display_name))
        self.sudo().write({'sgc_approval_state': 'to_approve', 'sgc_reviewed_by_id': user.id,
                           'sgc_reviewed_on': fields.Datetime.now()})
        return True

    def action_sgc_approve(self):
        user = self.env.user
        for record in self:
            if record.sgc_approval_state != 'to_approve':
                raise UserError(_("%s is not waiting for an approval.", record.display_name))
            group = 'sgc_finance_approval.group_cfo' if record.sgc_needs_cfo else 'sgc_finance_approval.group_approver'
            if not user.has_group(group):
                raise UserError(_("%s is above the CFO threshold: only the CFO, Management or an administrator can approve it.", record.display_name)
                                if record.sgc_needs_cfo else _("Only a finance approver can approve."))
            if user in record._sgc_people() | record.sgc_reviewed_by_id:
                raise UserError(_("%s was registered, submitted or reviewed by you: another approver must approve it.",
                                  record.display_name))
        self.sudo().write({'sgc_approval_state': 'approved', 'sgc_approved_by_id': user.id,
                           'sgc_approved_on': fields.Datetime.now()})
        # the approval is the authority: Management and administrators approve
        # without needing accounting rights (sudo keeps the approver as the user)
        self.sudo()._sgc_post_approved()
        return True

    def action_sgc_return(self):
        """ Send back to the person who registered it, for a correction. """
        user = self.env.user
        if not (user.has_group('sgc_finance_approval.group_reviewer')
                or user.has_group('sgc_finance_approval.group_approver')):
            raise UserError(_("Only a finance reviewer or approver can return a record."))
        if self.filtered(lambda r: r.sgc_approval_state not in ('to_review', 'to_approve')):
            raise UserError(_("Only records waiting for a review or an approval can be returned."))
        self._sgc_reset()
        return True


class AccountMove(models.Model):
    _name = 'account.move'
    _inherit = ['account.move', 'sgc.finance.approval.mixin']

    sgc_company_ref = fields.Char('Company Reference', compute='_compute_sgc_company_ref', store=True,
                                  index='trigram')

    @api.depends('name', 'company_id.sgc_short_code')
    def _compute_sgc_company_ref(self):
        for move in self:
            move.sgc_company_ref = company_ref(move, move.name)

    def _sgc_in_scope(self):
        return self.filtered(lambda m: m.move_type in INVOICE_TYPES)

    def _sgc_amount(self):
        return abs(self.amount_total_signed)

    def _sgc_post_approved(self):
        self.action_post()
        # an installment invoice takes the customer's open advances once posted
        if 'sale.contract.installment' in self.env:
            lines = self.env['sale.contract.installment'].sudo().search([('invoice_id', 'in', self.ids)])
            if lines:
                lines._apply_open_advances()

    def _sgc_check_postable(self):
        """ The completeness checks Odoo's _post runs (same messages), done at Confirm so an
        incomplete invoice or bill is refused at entry instead of reaching the reviewer.
        ponytail: mirrors account.move._post of Odoo 19; re-check it when Odoo is upgraded. """
        msgs = set()
        for move in self:
            if not move.line_ids.filtered(lambda l: l.display_type not in ('line_section', 'line_subsection', 'line_note')):
                msgs.add(_("Even magicians can't post nothing!"))
            if not move.partner_id:
                msgs.add(_("The 'Customer' field is required to validate the invoice.") if move.is_sale_document()
                         else _("The field 'Vendor' is required, please complete it to validate the Vendor Bill."))
            if not move.invoice_date and move.is_purchase_document(include_receipts=True):
                msgs.add(_("The Bill/Refund date is required to validate this document."))
            if move.currency_id.compare_amounts(move.amount_total, 0.0) < 0:
                msgs.add(_("You cannot validate an invoice with a negative total amount. "
                           "You should create a credit note instead."))
            if not move.journal_id.active:
                msgs.add(_("You cannot post an entry in an archived journal (%(journal)s)", journal=move.journal_id.display_name))
            if move.display_inactive_currency_warning:
                msgs.add(_("You cannot validate a document with an inactive currency: %s", move.currency_id.name))
            if move.line_ids.account_id.filtered(lambda a: not a.active):
                msgs.add(_("A line of this move is using a archived account, you cannot post it."))
            move.line_ids._check_constrains_account_id_journal_id()
        if msgs:
            raise UserError("\n".join(sorted(msgs)))

    def _post(self, soft=True):
        held = self.filtered(lambda m: m.state == 'draft')._sgc_held()
        held._sgc_check_postable()
        held._sgc_hold()
        rest = self - held
        return super(AccountMove, rest)._post(soft=soft) if rest else rest

    def button_draft(self):
        res = super().button_draft()
        self._sgc_in_scope()._sgc_reset()
        return res


class AccountPayment(models.Model):
    _name = 'account.payment'
    _inherit = ['account.payment', 'sgc.finance.approval.mixin']

    sgc_company_ref = fields.Char('Company Reference', compute='_compute_sgc_company_ref', store=True,
                                  index='trigram')

    @api.depends('name', 'company_id.sgc_short_code')
    def _compute_sgc_company_ref(self):
        for payment in self:
            payment.sgc_company_ref = company_ref(payment, payment.name)

    def _sgc_in_scope(self):
        return self

    def _sgc_amount(self):
        return abs(self.amount_company_currency_signed or self.amount)

    def _sgc_post_approved(self):
        self.action_post()
        self._sgc_reconcile_invoices()

    def _sgc_reconcile_invoices(self):
        """ What Register Payment would have done had the payment been posted
        at once: match it with the invoices it was registered for. """
        for payment in self:
            invoices = payment.invoice_ids.filtered(lambda m: m.state == 'posted')
            if not invoices or not payment.move_id:
                continue
            pay_lines = payment.move_id.line_ids.filtered(
                lambda l: l.account_id.account_type in ('asset_receivable', 'liability_payable') and not l.reconciled)
            for account in pay_lines.account_id:
                (pay_lines + invoices.line_ids).filtered(
                    lambda l: l.account_id == account and not l.reconciled).reconcile()

    def write(self, vals):
        # Every way a payment is posted in Odoo 19 (Confirm, Register Payment,
        # which posts while creating it, any module) writes state in_process or
        # paid, and that write posts its journal entry: hold it here.
        if vals.get('state') in ('in_process', 'paid'):
            held = self.filtered(lambda p: p.state == 'draft')._sgc_held()
            if held:
                held._sgc_hold()
                others = self - held
                if others:
                    super(AccountPayment, others).write(vals)
                rest = {k: v for k, v in vals.items() if k != 'state'}
                return super(AccountPayment, held).write(rest) if rest else True
        return super().write(vals)

    def _sgc_hold(self):
        super()._sgc_hold()
        # cash only: the voucher number comes with the submission, so the voucher can be
        # printed while it is under approval (it still posts only once approved)
        self.filtered(lambda p: p.sgc_approval_state == 'to_review')._sgc_issue_voucher_no()

    def action_draft(self):
        res = super().action_draft()
        self._sgc_reset()
        return res


# -- modules with their own approver: their postings are not held -----------

class PdcCheque(models.Model):
    _inherit = 'sgc.pdc.cheque'

    sgc_company_ref = fields.Char('Company Reference', compute='_compute_sgc_company_ref')

    @api.depends('name', 'company_id.sgc_short_code')
    def _compute_sgc_company_ref(self):
        for cheque in self:
            cheque.sgc_company_ref = company_ref(cheque, cheque.name)

    def _create_holding_payment(self, account):
        return super(PdcCheque, self.with_context(**{SKIP: True}))._create_holding_payment(account)

    def _create_payment(self):
        return super(PdcCheque, self.with_context(**{SKIP: True}))._create_payment()

    def _post_clearing(self):
        return super(PdcCheque, self.with_context(**{SKIP: True}))._post_clearing()


class IntercompanyDocument(models.Model):
    _inherit = 'intercompany.document'

    def _create_payment(self, company, partner, payment_type, amount, date):
        return super(IntercompanyDocument, self.with_context(**{SKIP: True}))._create_payment(
            company, partner, payment_type, amount, date)

    def action_post_origin(self):
        return super(IntercompanyDocument, self.with_context(**{SKIP: True})).action_post_origin()

    def action_post_counterpart(self):
        return super(IntercompanyDocument, self.with_context(**{SKIP: True})).action_post_counterpart()


class EscrowRelease(models.Model):
    _inherit = 'escrow.release'

    def _create_release_entry(self):
        return super(EscrowRelease, self.with_context(**{SKIP: True}))._create_release_entry()
