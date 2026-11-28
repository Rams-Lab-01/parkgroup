# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class IntercompanyGroup(models.Model):
    _name = 'intercompany.group'
    _description = 'Intercompany Group'
    _inherit = ['mail.thread']
    _order = 'name'

    name = fields.Char(required=True, tracking=True)
    code = fields.Char(required=True, copy=False, tracking=True)
    parent_company_id = fields.Many2one(
        'res.company', required=True, tracking=True,
        string='Parent Company',
    )
    currency_id = fields.Many2one(
        'res.currency', required=True,
        default=lambda self: self.env.company.currency_id,
    )
    member_ids = fields.One2many(
        'intercompany.group.member', 'group_id',
        string='Members',
    )
    member_count = fields.Integer(compute='_compute_member_count')

    # Candidate-matching defaults. These are NOT posting authority.
    amount_tolerance = fields.Monetary(
        string='Amount Tolerance', default=1.0,
        currency_field='currency_id',
        help='Default amount tolerance used to propose candidate matches only.',
    )
    date_tolerance_days = fields.Integer(
        string='Date Tolerance (Days)', default=5,
        help='Default date tolerance used to propose candidate matches only.',
    )

    # v1 is draft-only. The field is kept for forward compatibility and UI.
    counterpart_policy = fields.Selection(
        [('draft_only', 'Draft Only')],
        string='Counterpart Posting Policy',
        default='draft_only', required=True,
    )
    auto_write_off = fields.Boolean(
        string='Auto Write-Off', default=False,
        help='Must remain disabled in v1. Write-offs require evidence and approval.',
    )
    shadow_mode = fields.Boolean(
        string='Shadow Mode', default=True,
        help='Log proposed agency receipts without posting. Disable only after Finance sign-off.',
    )
    approval_limit = fields.Monetary(
        string='Approval Limit', currency_field='currency_id', default=0.0,
        help='Documents above this amount require manager approval. Zero disables the amount check.',
    )

    consolidation_company_id = fields.Many2one(
        'res.company', string='Consolidation Destination',
        help='Dedicated consolidation-only company that receives elimination journals.',
    )
    elimination_journal_id = fields.Many2one(
        'account.journal', string='Elimination Journal',
        domain="[('type', '=', 'general')]",
    )
    active = fields.Boolean(default=True)

    @api.depends('member_ids')
    def _compute_member_count(self):
        for group in self:
            group.member_count = len(group.member_ids)

    @api.constrains('member_ids')
    def _check_members(self):
        for group in self:
            companies = group.member_ids.mapped('company_id')
            if len(companies) != len(group.member_ids):
                raise ValidationError(_('A company can only be a member once.'))


class IntercompanyGroupMember(models.Model):
    _name = 'intercompany.group.member'
    _description = 'Intercompany Group Member'
    _order = 'group_id, sequence, id'

    group_id = fields.Many2one(
        'intercompany.group', required=True, ondelete='cascade',
    )
    sequence = fields.Integer(default=10)
    company_id = fields.Many2one(
        'res.company', required=True,
    )
    partner_id = fields.Many2one(
        'res.partner', required=True,
        help='Partner record representing this company in other companies\' books.',
    )
    role = fields.Selection(
        [('parent', 'Parent'), ('subsidiary', 'Subsidiary')],
        default='subsidiary', required=True,
    )
    ownership_pct = fields.Float(string='Ownership %', default=100.0)
    receivable_account_id = fields.Many2one(
        'account.account', string='IC Receivable Account',
    )
    payable_account_id = fields.Many2one(
        'account.account', string='IC Payable Account',
    )
    clearing_account_id = fields.Many2one(
        'account.account', string='IC Clearing Account',
    )
    sales_journal_id = fields.Many2one(
        'account.journal', string='Sales Journal',
        domain="[('type', '=', 'sale'), ('company_id', '=', company_id)]",
    )
    purchase_journal_id = fields.Many2one(
        'account.journal', string='Purchase Journal',
        domain="[('type', '=', 'purchase'), ('company_id', '=', company_id)]",
    )
    general_journal_id = fields.Many2one(
        'account.journal', string='General Journal',
        domain="[('type', '=', 'general'), ('company_id', '=', company_id)]",
    )
    sequence_prefix = fields.Char(string='Sequence Prefix')
    active = fields.Boolean(default=True)

    @api.constrains('group_id', 'company_id')
    def _check_unique_company(self):
        for member in self:
            if self.search_count([
                ('group_id', '=', member.group_id.id),
                ('company_id', '=', member.company_id.id),
                ('id', '!=', member.id),
            ]):
                raise ValidationError(_(
                    '%(company)s is already a member of this group.',
                    company=member.company_id.display_name,
                ))


class IntercompanyTransactionType(models.Model):
    _name = 'intercompany.transaction.type'
    _description = 'Intercompany Transaction Type'
    _order = 'sequence, code'

    code = fields.Char(required=True)
    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    document_type = fields.Selection(
        [('out_invoice', 'Out Invoice'), ('in_invoice', 'In Invoice'),
         ('entry', 'Journal Entry')],
        default='out_invoice', required=True,
    )
    origin_account_id = fields.Many2one('account.account', string='Origin Account')
    counterpart_account_id = fields.Many2one('account.account', string='Counterpart Account')
    origin_journal_id = fields.Many2one(
        'account.journal', string='Origin Journal',
        domain="[('type', 'in', ('sale', 'general'))]",
    )
    counterpart_journal_id = fields.Many2one(
        'account.journal', string='Counterpart Journal',
        domain="[('type', 'in', ('purchase', 'general'))]",
    )
    tax_id = fields.Many2one('account.tax', string='Origin Tax')
    counterpart_tax_id = fields.Many2one(
        'account.tax', string='Counterpart Tax',
        help='Tax applied in the receiving company. Do not blindly copy the origin tax.',
    )
    requires_counterpart = fields.Boolean(default=True)
    approval_required = fields.Boolean(
        string='Approval Required', default=False,
        help='Force approval regardless of the group amount limit.',
    )
    active = fields.Boolean(default=True)


class IntercompanyAccountMap(models.Model):
    _name = 'intercompany.account.map'
    _description = 'Intercompany Account Map'
    _order = 'group_id, origin_company_id, counterpart_company_id, transaction_type_id'

    group_id = fields.Many2one(
        'intercompany.group', required=True, ondelete='cascade',
    )
    origin_company_id = fields.Many2one('res.company', required=True)
    counterpart_company_id = fields.Many2one('res.company', required=True)
    transaction_type_id = fields.Many2one(
        'intercompany.transaction.type', required=True,
    )
    product_id = fields.Many2one('product.product')
    origin_account_id = fields.Many2one('account.account')
    counterpart_account_id = fields.Many2one('account.account')
    origin_tax_id = fields.Many2one(
        'account.tax', string='Origin Tax',
        domain="[('type_tax_use', '=', 'sale')]",
    )
    counterpart_tax_id = fields.Many2one(
        'account.tax', string='Counterpart Tax',
        domain="[('type_tax_use', '=', 'purchase')]",
    )
    payment_term_id = fields.Many2one(
        'account.payment.term', string='Counterpart Payment Term',
    )
    analytic_distribution = fields.Json(string='Analytic Distribution')
    effective_from = fields.Date(default=fields.Date.context_today)
    effective_to = fields.Date()
    approved_by = fields.Many2one('res.users', string='Approved By')
    active = fields.Boolean(default=True)

    @api.constrains('origin_company_id', 'counterpart_company_id')
    def _check_companies(self):
        for mapping in self:
            if mapping.origin_company_id == mapping.counterpart_company_id:
                raise ValidationError(_(
                    'Origin and counterpart companies must be different.',
                ))