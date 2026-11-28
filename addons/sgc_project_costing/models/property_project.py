# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Project costing overlay on ``property.project``.

Mirrors the escrow module: every financial figure is a *query* over the
standard analytic ledger (``account.analytic.line``) and the purchase
commitments that carry an analytic distribution. There is no shadow subledger.

Odoo 19 analytic model reference (verified against the deployed schema):

* ``account.analytic.account`` links to a ``plan_id`` (there is no ``type`` and
  no ``parent_id`` on accounts; plans are the hierarchy).
* ``account.analytic.line`` is linked by ``account_id`` and holds ``amount``.
* Purchase order lines carry a JSON ``analytic_distribution`` and the searchable
  helper ``distribution_analytic_account_ids`` -- there is no single
  ``analytic_account_id`` on ``purchase.order.line`` any more.

What this overlay adds on top of the P0.1/P0.2 foundation
---------------------------------------------------------
* a **per-category budget breakdown** (``project.cost.budget``), so the reader
  sees where the money is going, not just the total;
* **allocation checks** -- how much of the approved project budget is actually
  distributed across categories, and how much is still unallocated;
* **developer KPIs** -- cost per unit, cost per sqm, cost as a percentage of
  GDV, budget per unit -- which is the form the feasibility question is asked in.
"""

from odoo import api, fields, models, _

# ``account.account.account_type`` values that represent spend. Verified against
# the installed Odoo 19 selection, which also carries ``expense_other``; it is
# included because it is genuinely an expense account and excluding it would
# understate Costed.
# The costing predicate now also honours ``account.account.is_project_cost_account``,
# so capitalised development cost (700001-700009, account type
# ``asset_non_current``) is counted without re-classifying the balance sheet.
from .account_account import PROJECT_COST_EXPENSE_TYPES  # noqa: E402,F401


class PropertyProjectCosting(models.Model):
    """Project costing overlay on property.project."""

    _inherit = 'property.project'

    # ---------- Core field declarations ----------
    currency_id = fields.Many2one(
        'res.currency',
        string='Project Currency',
        related='company_id.currency_id',
        store=True,
        readonly=True,
        help='Currency of the project (from the company).',
    )

    project_analytic_account_id = fields.Many2one(
        'account.analytic.account',
        string='Analytic Account',
        tracking=True,
        help='Analytic account linked to this project for cost tracking.',
    )

    # Virtual one2many over the unit table. ``property.project`` has no o2m to
    # ``property.details`` in the base module (it counts units with a search),
    # so this field is declared here purely to give the developer KPIs a real
    # dependency: without it, GDV and cost-per-sqm would never recompute when a
    # unit's price or area is edited. It adds no column.
    property_details_ids = fields.One2many(
        'property.details', 'project_id', string='Unit Records',
        help='Units in this project (technical field used by the KPIs).',
    )

    # ---------- Budget & costing ----------
    project_budget = fields.Monetary(
        string='Project Budget',
        currency_field='currency_id',
        default=0.0,
        tracking=True,
        help='Total approved budget for this development project.',
    )
    analytic_account_budget = fields.Monetary(
        string='Budgeted (Analytic)',
        currency_field='currency_id',
        compute='_compute_budget_totals',
        help='Mirrors Project Budget.',
    )
    analytic_costed = fields.Monetary(
        string='Costed',
        currency_field='currency_id',
        compute='_compute_budget_totals',
        help='Sum of analytic lines (actual costs) posted to this project.',
    )
    analytic_committed = fields.Monetary(
        string='Committed',
        currency_field='currency_id',
        compute='_compute_budget_totals',
        help='Sum of confirmed purchase order lines carrying this project on '
             'their analytic distribution.',
    )
    analytic_remaining = fields.Monetary(
        string='Remaining',
        currency_field='currency_id',
        compute='_compute_budget_totals',
        help='Budget minus actual cost.',
    )

    # ---------- Category budget breakdown ----------
    cost_budget_ids = fields.One2many(
        'project.cost.budget', 'project_id', string='Budget by Category',
        help='One budget line per developer cost category. The category '
             'breakdown behind the single Project Budget figure.',
    )
    cost_budget_count = fields.Integer(
        string='Categories', compute='_compute_budget_allocation',
    )
    cost_category_count = fields.Integer(
        string='Categories Budgeted',
        compute='_compute_budget_allocation',
        help='How many developer cost categories carry a non-zero budget.',
    )
    budget_allocated = fields.Monetary(
        string='Budget Allocated',
        currency_field='currency_id',
        compute='_compute_budget_allocation',
        help='Sum of the category budget lines. What the controller has '
             'actually distributed.',
    )
    budget_unallocated = fields.Monetary(
        string='Budget Unallocated',
        currency_field='currency_id',
        compute='_compute_budget_allocation',
        help='Project Budget minus Budget Allocated. A large positive figure '
             'means the approved budget is not yet spread across the WBS.',
    )
    budget_allocation_pct = fields.Float(
        string='% Budget Allocated',
        compute='_compute_budget_allocation',
        help='Budget Allocated / Project Budget. 100% means every dirham of '
             'the approved budget sits on a cost category.',
    )

    # ---------- Collection timeline ----------
    expected_collections = fields.Monetary(
        string='Expected Collections',
        currency_field='currency_id',
        compute='_compute_collection_timeline',
        help='Sum of planned collection milestones.',
    )
    actual_collections = fields.Monetary(
        string='Actual Collections',
        currency_field='currency_id',
        compute='_compute_collection_timeline',
        help='Sum of collection milestones actually collected.',
    )
    collection_variance = fields.Monetary(
        string='Collection Variance',
        currency_field='currency_id',
        compute='_compute_collection_timeline',
        help='Actual collections minus expected.',
    )

    # ---------- Project health ----------
    cash_position = fields.Monetary(
        string='Cash Position',
        currency_field='currency_id',
        compute='_compute_project_health',
        help='Actual collections minus actual costs.',
    )
    burn_rate = fields.Float(
        string='Burn Rate (%)',
        compute='_compute_project_health',
        help='Actual costs as a percentage of budget.',
    )
    budget_variance = fields.Monetary(
        string='Budget Variance',
        currency_field='currency_id',
        compute='_compute_project_health',
        help='Budget minus actual cost.',
    )
    budget_variance_percent = fields.Float(
        string='Budget Variance %',
        compute='_compute_project_health',
        help='Variance as a percentage of budget.',
    )

    # ---------- Developer KPIs ----------
    # These are deliberately *not* stored. They are derived from the unit table
    # and the costed figure, both of which are themselves computed; storing them
    # would add three columns to ``property.project`` and create a trigger-order
    # dependency (a stored field depending on a non-stored one) for figures that
    # are only ever read in the form and the report.
    gdv = fields.Monetary(
        string='GDV',
        currency_field='currency_id',
        compute='_compute_developer_kpis',
        help='Gross Development Value: the sum of the sale prices of every '
             'unit in this project.',
    )
    saleable_area = fields.Float(
        string='Saleable Area (sqm)',
        compute='_compute_developer_kpis',
        help='Total built-up area of every unit in this project.',
    )
    cost_per_unit = fields.Monetary(
        string='Cost per Unit',
        currency_field='currency_id',
        compute='_compute_developer_kpis',
        help='Costed / number of units. The figure a developer compares with '
             'the per-unit budget.',
    )
    budget_per_unit = fields.Monetary(
        string='Budget per Unit',
        currency_field='currency_id',
        compute='_compute_developer_kpis',
        help='Project Budget / number of units.',
    )
    cost_per_sqm = fields.Monetary(
        string='Cost per Sqm',
        currency_field='currency_id',
        compute='_compute_developer_kpis',
        help='Costed / saleable area.',
    )
    cost_to_gdv_pct = fields.Float(
        string='Cost to GDV (%)',
        compute='_compute_developer_kpis',
        help='Costed / GDV. The headline development-margin sanity check: a '
             'residential project running much above ~55-60% before finance, '
             'marketing and contingency is worth a second look.',
    )
    unit_count = fields.Integer(
        string='Units',
        compute='_compute_developer_kpis',
        help='Number of units (property.details rows) in this project.',
    )

    # ---------- Milestones ----------
    cost_milestone_ids = fields.One2many(
        'project.cost.milestone', 'project_id', string='Cost Milestones',
        help='Planned and actual cost / collection milestones.',
    )
    cost_milestone_count = fields.Integer(
        string='Milestones', compute='_compute_cost_milestone_count',
    )
    overdue_milestone_count = fields.Integer(
        string='Overdue', compute='_compute_cost_milestone_count',
        help='Milestones whose planned date has passed with no actual date.',
    )

    # ---------- Computes ----------
    @api.model_create_multi
    def create(self, vals_list):
        """Seed the category budget matrix for every new project.

        The 19.0.3.0.0 migration backfills the four existing projects. A project
        created afterwards must get the same thirteen rows automatically, or it
        would silently have no category breakdown until somebody remembered to
        add one by hand -- which is exactly the failure mode the matrix exists
        to prevent.
        """
        projects = super().create(vals_list)
        projects._seed_category_budget_matrix()
        return projects

    def _seed_category_budget_matrix(self):
        """Create one zero-budget line per developer cost category.

        Idempotent: categories that already have a line are skipped, so calling
        this again (or on a project that already has a matrix) is a no-op.

        Runs as **sudo** on purpose. This is called from
        ``property.project.create``, so the creating user may be a Property
        Manager who has the right to create a project but *not* the
        Project Costing manager group that owns ``project.cost.budget``. Without
        sudo, the seed would raise an AccessError and block the creation of an
        otherwise perfectly valid project. The rows are all zero-value
        placeholders, so there is nothing here a user could abuse.

        The ``search`` results are mapped to a **set of ids**, not recordsets.
        ``set(existing.mapped('category_id'))`` yields a set of recordsets, and
        ``category.id in <set of recordsets>`` is always False -- which made the
        guard silently useless and let the seed walk into the
        ``(project_id, category_id, company_id)`` unique constraint on a re-run.
        """
        Budget = self.env['project.cost.budget'].sudo()
        categories = self.env['project.cost.category'].sudo().search([])
        if not categories:
            return Budget
        for project in self:
            existing = Budget.search([('project_id', '=', project.id)])
            done = set(existing.mapped('category_id').ids)
            to_create = [
                {
                    'project_id': project.id,
                    'category_id': category.id,
                    'budget_amount': 0.0,
                    'company_id': project.company_id.id or self.env.company.id,
                }
                for category in categories
                if category.id not in done
            ]
            if to_create:
                Budget.create(to_create)
        return Budget

    @api.depends('cost_milestone_ids')
    def _compute_cost_milestone_count(self):
        for project in self:
            project.cost_milestone_count = len(project.cost_milestone_ids)
            project.overdue_milestone_count = len(
                project.cost_milestone_ids.filtered(
                    lambda m: m.state == 'overdue'))

    @api.depends(
        'project_budget',
        'project_analytic_account_id',
    )
    def _compute_budget_totals(self):
        AnalyticLine = self.env['account.analytic.line']
        PurchaseLine = self.env['purchase.order.line']
        for project in self:
            account = project.project_analytic_account_id
            # ``account.line_ids`` does not reliably expose every analytic line
            # in Odoo 19 (its o2m inverse is not ``account_id``), so query the
            # ledger directly by ``account_id``.
            # Odoo 19 stores analytic ``amount`` as ``-balance * pct``, so costs are
            # negative and negating them yields positive spend. Lines are
            # classified by the account type of ``general_account_id``, never
            # by sign: a customer credit note is an income-account DEBIT and so
            # is negative too, and a sign test counts it as spend. Lines with no
            # ``general_account_id`` are unclassifiable and are reported
            # separately rather than guessed at.
            cost_lines = AnalyticLine.search([
                ('account_id', '=', account.id),
                '|',
                ('general_account_id.is_project_cost_account', '=', True),
                ('general_account_id.account_type', 'in', PROJECT_COST_EXPENSE_TYPES),
            ]) if account else AnalyticLine
            costed = -sum(cost_lines.mapped('amount')) if account else 0.0
            committed = 0.0
            if account:
                po_lines = PurchaseLine.search([
                    ('distribution_analytic_account_ids', 'in', account.ids),
                    ('order_id.state', 'in', ('purchase', 'done')),
                ])
                for line in po_lines:
                    distribution = line.analytic_distribution or {}
                    # Keys of analytic_distribution are stringified account ids.
                    percentage = distribution.get(str(account.id), 0.0) or 0.0
                    committed += line.price_subtotal * percentage / 100.0
            project.analytic_account_budget = project.project_budget
            project.analytic_costed = costed
            project.analytic_committed = committed
            project.analytic_remaining = project.project_budget - costed

    @api.depends(
        'cost_budget_ids.budget_amount',
        'cost_budget_ids.category_id',
        'project_budget',
    )
    def _compute_budget_allocation(self):
        """How much of the project budget is actually spread across the WBS."""
        for project in self:
            lines = project.cost_budget_ids
            allocated = sum(lines.mapped('budget_amount'))
            budget = project.project_budget or 0.0
            project.cost_budget_count = len(lines)
            project.cost_category_count = len(
                lines.filtered(lambda line: line.budget_amount))
            project.budget_allocated = allocated
            project.budget_unallocated = budget - allocated
            project.budget_allocation_pct = (
                (allocated / budget * 100.0) if budget else 0.0
            )

    @api.depends(
        'cost_milestone_ids.milestone_type',
        'cost_milestone_ids.planned_amount',
        'cost_milestone_ids.actual_amount',
    )
    def _compute_collection_timeline(self):
        for project in self:
            collections = project.cost_milestone_ids.filtered(
                lambda m: m.milestone_type == 'collection')
            expected = sum(collections.mapped('planned_amount'))
            actual = sum(collections.mapped('actual_amount'))
            project.expected_collections = expected
            project.actual_collections = actual
            project.collection_variance = actual - expected

    @api.depends('actual_collections', 'analytic_costed', 'project_budget')
    def _compute_project_health(self):
        for project in self:
            costs = project.analytic_costed or 0.0
            budget = project.project_budget or 0.0
            collections = project.actual_collections or 0.0
            project.cash_position = collections - costs
            project.burn_rate = (costs / budget * 100.0) if budget else 0.0
            project.budget_variance = budget - costs
            project.budget_variance_percent = (
                ((budget - costs) / budget * 100.0) if budget else 0.0
            )

    @api.depends(
        'property_details_ids.sale_price',
        'property_details_ids.area',
        'analytic_costed',
        'project_budget',
    )
    def _compute_developer_kpis(self):
        """Cost per unit / per sqm / per GDV -- the feasibility question.

        ``property.details`` is the unit table. ``sale_price`` is the contracted
        or asking price of the unit and ``area`` its built-up area, so summing
        them over the project yields GDV and saleable area with no extra model.
        ``property_details_ids`` is the virtual o2m declared above; without a
        real field here the KPIs would never recompute when a unit is re-priced.
        """
        for project in self:
            units = project.property_details_ids
            gdv = sum(units.mapped('sale_price'))
            area = sum(units.mapped('area'))
            units_count = len(units)
            costed = project.analytic_costed or 0.0
            budget = project.project_budget or 0.0

            project.gdv = gdv
            project.saleable_area = area
            project.unit_count = units_count
            project.cost_per_unit = (costed / units_count) if units_count else 0.0
            project.budget_per_unit = (budget / units_count) if units_count else 0.0
            project.cost_per_sqm = (costed / area) if area else 0.0
            project.cost_to_gdv_pct = (costed / gdv * 100.0) if gdv else 0.0

    # ---------- Navigation actions ----------
    def get_recent_analytic_lines(self, limit=20):
        """Recent analytic lines for the report template (search-based, since
        ``account.analytic.account.line_ids`` is unreliable in Odoo 19)."""
        self.ensure_one()
        if not self.project_analytic_account_id:
            return self.env['account.analytic.line']
        return self.env['account.analytic.line'].search(
            [('account_id', '=', self.project_analytic_account_id.id)],
            order='date desc, id desc', limit=limit,
        )

    def action_view_analytic_account(self):
        self.ensure_one()
        action = {
            'type': 'ir.actions.act_window',
            'name': _('Analytic Account'),
            'res_model': 'account.analytic.account',
            'view_mode': 'form',
        }
        if self.project_analytic_account_id:
            action['res_id'] = self.project_analytic_account_id.id
        else:
            action['view_mode'] = 'list,form'
        return action

    def action_view_analytic_lines(self):
        self.ensure_one()
        domain = [('account_id', '=', self.project_analytic_account_id.id)]
        return {
            'type': 'ir.actions.act_window',
            'name': _('Analytic Lines'),
            'res_model': 'account.analytic.line',
            'view_mode': 'list,form',
            'domain': domain,
            'context': {'search_default_group_by_account': 1},
        }

    def action_view_cost_milestones(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Cost Milestones'),
            'res_model': 'project.cost.milestone',
            'view_mode': 'list,form',
            'domain': [('project_id', '=', self.id)],
            'context': {'default_project_id': self.id},
        }

    def action_open_collection_timeline(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Collection Timeline'),
            'res_model': 'project.cost.milestone',
            'view_mode': 'list,form',
            'domain': [
                ('project_id', '=', self.id),
                ('milestone_type', '=', 'collection'),
            ],
            'context': {'default_project_id': self.id, 'default_milestone_type': 'collection'},
        }

    def action_view_cost_budget(self):
        """Open this project's budget-by-category lines."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Budget by Category'),
            'res_model': 'project.cost.budget',
            'view_mode': 'list,form',
            'domain': [('project_id', '=', self.id)],
            'context': {
                'default_project_id': self.id,
                'search_default_group_by_cost_group': 1,
            },
        }

    def action_open_cost_report(self):
        self.ensure_one()
        return self.env.ref(
            'sgc_project_costing.action_report_project_cost'
        ).report_action(self)

    def action_open_project_start_wizard(self):
        """Open the wizard that creates the analytic account and sets the budget."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Set Budget & Analytic Account'),
            'res_model': 'project.start.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'active_id': self.id, 'default_project_id': self.id},
        }