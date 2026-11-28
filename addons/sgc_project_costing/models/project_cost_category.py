# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""``project.cost.category`` -- the developer cost taxonomy (WBS cost axis).

This is the single list of cost buckets a residential development project can spend
into: land, infrastructure, consultancy, construction, MEP and finishes, authority
fees, sales and marketing, finance, escrow, contingency and other.

It is deliberately small and stable. Every GL account that carries development cost
maps to exactly one category, and every budget line, milestone, purchase order and
recharge line references a category. That single axis is what makes cost-per-category,
cost-per-building and the developer feasibility P&L possible without a second
sub-ledger.

This overlay adds the two things the bare taxonomy lacked: **mail.thread**, so the
chatter records who changed a category's scope or policy note, and a **group-wide
roll-up** (budget / costed / committed across every project) so the category
register answers "where is the money going" without opening four projects.
"""

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class ProjectCostCategory(models.Model):
    """Developer cost category (WBS cost taxonomy)."""

    _name = 'project.cost.category'
    _description = 'Developer Cost Category (WBS cost taxonomy)'
    # mail.thread makes the ``tracking=True`` fields below live: a category's
    # code, group and policy note are exactly the fields an auditor asks "when
    # did this change and who approved it" about.
    _inherit = ['mail.thread']
    _order = 'sequence, code, id'

    name = fields.Char(
        string='Category', required=True, tracking=True,
    )
    code = fields.Char(
        string='Code', required=True, size=16, tracking=True,
        help="Stable code used on vendor bills, purchase orders, budgets and "
             "intercompany recharges (e.g. CONST-01).",
    )
    sequence = fields.Integer(string='Sequence', default=10)
    parent_id = fields.Many2one(
        'project.cost.category', string='Parent Category',
        ondelete='cascade', index=True,
        help="Sub-category. A category with a parent is a reporting line only; "
             "budgets and milestones are posted on leaf categories.",
    )
    cost_group = fields.Selection(
        [
            ('land', 'Land & Acquisition'),
            ('infrastructure', 'Infrastructure & Enabling Works'),
            ('consultancy', 'Consultancy & Design'),
            ('construction', 'Main Construction'),
            ('mep_finishes', 'MEP, Finishes & Landscaping'),
            ('authority', 'Authority Fees & Permits'),
            ('sales_marketing', 'Sales, Marketing & Commissions'),
            ('finance', 'Finance & Holding Costs'),
            ('escrow', 'Escrow & Release Costs'),
            ('contingency', 'Contingency Reserve'),
            ('other', 'Other Project Cost'),
        ],
        string='Cost Group', required=True, default='other', tracking=True,
        help="The ten developer cost categories. Used for board-level reporting.",
    )
    is_contingency = fields.Boolean(
        string='Contingency Line', default=False, tracking=True,
        help="Contingency lines carry a burn-rate: how much of the reserve has "
             "been consumed and how much head-room is left.",
    )
    allocation_basis = fields.Selection(
        [
            ('direct', 'Direct to Project'),
            ('gfa', 'Pro-rata Gross Floor Area'),
            ('nsa', 'Pro-rata Net Sellable Area'),
            ('units', 'Pro-rata Unit Count'),
            ('equal', 'Equal Split'),
            ('manual', 'Manual Allocation'),
        ],
        string='Default Allocation', default='direct', tracking=True,
        help="Default driver used when this cost is shared across the buildings "
             "of a project.",
    )
    budget_owner_id = fields.Many2one(
        'res.users', string='Budget Owner', tracking=True,
        help="Accountable owner for this category's budget and variance review.",
    )
    company_id = fields.Many2one(
        'res.company', string='Company',
        default=lambda self: self.env.company, index=True,
    )
    account_ids = fields.One2many(
        'account.account', 'project_cost_category_id', string='GL Accounts',
        help="Chart of accounts feeding this category.",
    )
    account_count = fields.Integer(
        string='Accounts', compute='_compute_account_count',
    )
    budget_line_ids = fields.One2many(
        'project.cost.budget', 'category_id', string='Budget Lines',
        help="One budget line per project that budgets this category.",
    )
    # ------------------------------------------------------------------
    # Group-wide roll-up (why the register is worth having)
    # ------------------------------------------------------------------
    project_count = fields.Integer(
        string='Projects',
        compute='_compute_rollup',
        help='Number of projects that carry a budget line for this category.',
    )
    budget_total = fields.Monetary(
        string='Total Budget',
        currency_field='currency_id',
        compute='_compute_rollup',
        help='Sum of the budget across every project that budgets this category.',
    )
    costed_total = fields.Monetary(
        string='Total Costed',
        currency_field='currency_id',
        compute='_compute_rollup',
        help='Sum of actual posted cost across every project.',
    )
    committed_total = fields.Monetary(
        string='Total Committed',
        currency_field='currency_id',
        compute='_compute_rollup',
        help='Sum of confirmed commitments across every project.',
    )
    currency_id = fields.Many2one(
        'res.currency',
        string='Currency',
        related='company_id.currency_id',
        readonly=True,
    )
    active = fields.Boolean(string='Active', default=True)
    note = fields.Text(
        string='Policy Note', tracking=True,
        help="Capitalization treatment, tax treatment or anything the controller "
             "must know before posting into this category.",
    )

    # ------------------------------------------------------------------
    # Category creation must reach existing projects
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        """Seed a budget line on every existing project for each new category.

        The 19.0.3.0.0 migration seeded the matrix for the categories that
        existed then. A category added later -- a new cost bucket, or a new
        company's taxonomy -- must appear on every existing project too, or the
        matrix silently loses a column and cost-per-category stops adding up to
        the project total. That is a data-integrity bug, not a missing feature.
        """
        categories = super().create(vals_list)
        categories._seed_budget_lines_for_existing_projects()
        return categories

    def _seed_budget_lines_for_existing_projects(self):
        """Create a zero budget line for these categories on every project.

        Idempotent. The guard maps to a set of **ids**: ``set(...mapped(...))``
        would be a set of recordsets and ``category.id in <recordsets>`` is
        always False, which silently disables the guard and lets a re-run hit
        the unique constraint.
        """
        Budget = self.env['project.cost.budget'].sudo()
        projects = self.env['property.project'].sudo().search([])
        if not projects or not self:
            return Budget
        new_category_ids = set(self.ids)
        to_create = []
        for project in projects:
            existing = Budget.search([('project_id', '=', project.id)])
            done = set(existing.mapped('category_id').ids)
            for category in self:
                if category.id in done:
                    continue
                to_create.append({
                    'project_id': project.id,
                    'category_id': category.id,
                    'budget_amount': 0.0,
                    'company_id': project.company_id.id or self.env.company.id,
                })
        if to_create:
            Budget.create(to_create)
        return Budget

    # ------------------------------------------------------------------
    # Constraints
    # ------------------------------------------------------------------
    _category_code_company_uniq = models.Constraint(
        'unique (code, company_id)',
        'A developer cost category code must be unique per company.',
    )

    @api.constrains('parent_id')
    def _check_parent_not_self(self):
        for category in self:
            if category.parent_id and category.parent_id == category:
                raise ValidationError(_(
                    'A cost category cannot be its own parent (%s).'
                ) % category.display_name)

    @api.constrains('cost_group', 'is_contingency')
    def _check_contingency_group(self):
        for category in self:
            if category.cost_group == 'contingency' and not category.is_contingency:
                raise ValidationError(_(
                    'Category %(name)s is in the Contingency cost group and must be '
                    'flagged as a contingency line so burn-rate tracking applies.'
                ) % {'name': category.display_name})

    # ------------------------------------------------------------------
    # Compute
    # ------------------------------------------------------------------
    @api.depends('account_ids')
    def _compute_account_count(self):
        for category in self:
            category.account_count = len(category.account_ids)

    @api.depends('budget_line_ids.budget_amount',
                 'budget_line_ids.costed',
                 'budget_line_ids.committed')
    def _compute_rollup(self):
        """Roll every project's budget line up to the category.

        Reads the already-computed ``costed`` / ``committed`` on the budget
        lines rather than re-querying the ledger per category: the budget lines
        are the single place that definition lives, so the register and the
        project form can never disagree.
        """
        for category in self:
            lines = category.budget_line_ids
            category.project_count = len(lines)
            category.budget_total = sum(lines.mapped('budget_amount'))
            category.costed_total = sum(lines.mapped('costed'))
            category.committed_total = sum(lines.mapped('committed'))

    # ------------------------------------------------------------------
    # Navigation
    # ------------------------------------------------------------------
    def action_view_budget_lines(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Budget Lines - %s') % self.display_name,
            'res_model': 'project.cost.budget',
            'view_mode': 'list,form',
            'domain': [('category_id', '=', self.id)],
            'context': {'default_category_id': self.id},
        }

    def action_view_gl_accounts(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('GL Accounts - %s') % self.display_name,
            'res_model': 'account.account',
            'view_mode': 'list,form',
            'domain': [('project_cost_category_id', '=', self.id)],
            'context': {'default_project_cost_category_id': self.id},
        }