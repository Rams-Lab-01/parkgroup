# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""``project.cost.budget`` -- the WBS budget line (cost axis of a project).

One row per ``(project, developer cost category)``. It is the *budget* side of the
same analytic ledger the rest of the module already queries, so ``Budget``,
``Costed`` and ``Committed`` on a row are three queries over data that already
exists -- there is still no shadow sub-ledger to reconcile.

Why a stored model rather than a computed breakdown
---------------------------------------------------
A computed ``One2many`` cannot be written to, and a budget the controller cannot
edit is not a budget. This model is therefore real and editable; every figure the
controller does *not* type (``costed``, ``committed``, ``variance``,
``remaining``, ``pct_used``) is computed from the analytic ledger and purchase
commitments and is read-only in the UI.

Scope note
----------
This is deliberately **category-level only**. It carries no phase and no building
dimension, because those are open management decisions (open_decisions.md #9) and
encoding them now would have to be undone when they land. The category axis is
decision-neutral: it holds whichever way the capitalisation and ownership
decisions go.
"""

from odoo import _, api, fields, models


class ProjectCostBudget(models.Model):
    """Budget line for one developer cost category on one project."""

    _name = 'project.cost.budget'
    _description = 'Project Cost Budget Line (WBS)'
    # mail.thread is not decoration: the ``tracking=True`` fields below are dead
    # parameters on a model that does not inherit it (Odoo only whitelists
    # ``tracking`` through mail.thread's _valid_field_parameter), and "who set
    # this category's budget, and when" is the first question a variance review
    # asks.
    _inherit = ['mail.thread']
    _order = 'project_id, category_id'

    # ------------------------------------------------------------------
    # Identity
    # ------------------------------------------------------------------
    project_id = fields.Many2one(
        'property.project',
        string='Project',
        required=True,
        ondelete='cascade',
        index=True,
        tracking=True,
        help='Development project this budget line belongs to.',
    )
    category_id = fields.Many2one(
        'project.cost.category',
        string='Cost Category',
        required=True,
        ondelete='restrict',
        index=True,
        tracking=True,
        help='Developer cost category (WBS cost axis) this budget covers.',
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        related='project_id.company_id',
        store=True,
        index=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        string='Currency',
        related='project_id.currency_id',
        store=True,
        readonly=True,
    )
    cost_group = fields.Selection(
        related='category_id.cost_group',
        string='Cost Group',
        store=True,
        readonly=True,
        help='Board-level grouping carried from the category.',
    )
    is_contingency = fields.Boolean(
        related='category_id.is_contingency',
        string='Contingency Line',
        store=True,
        readonly=True,
    )

    # ------------------------------------------------------------------
    # Budget (input)
    # ------------------------------------------------------------------
    budget_amount = fields.Monetary(
        string='Budget',
        currency_field='currency_id',
        default=0.0,
        tracking=True,
        help='Approved budget for this category on this project. Zero means '
             '"not yet allocated" -- it is not a variance until it is filled in.',
    )
    notes = fields.Text(
        string='Basis / Notes',
        help='What the budget is built on: BOQ ref, contract value, benchmark, '
             'or the reason it is still zero.',
    )

    # ------------------------------------------------------------------
    # Actuals (computed from the analytic ledger and commitments)
    # ------------------------------------------------------------------
    costed = fields.Monetary(
        string='Costed',
        currency_field='currency_id',
        compute='_compute_costs',
        help='Actual posted development cost in this category. Sum of the '
             'analytic lines on the project whose GL account maps to this '
             'category. Negated because Odoo stores analytic amount as '
             '``-balance * pct``.',
    )
    committed = fields.Monetary(
        string='Committed',
        currency_field='currency_id',
        compute='_compute_costs',
        help='Confirmed (not yet invoiced) purchase-order value in this '
             'category, apportioned by the project column of the distribution.',
    )
    forecast = fields.Monetary(
        string='Forecast at Completion',
        currency_field='currency_id',
        compute='_compute_costs',
        help='Costed + Committed. Deliberately *not* an estimate-to-complete '
             'model: it reports what is already spent or contractually promised, '
             'and leaves the uncommitted forecast to the controller.',
    )
    variance = fields.Monetary(
        string='Variance',
        currency_field='currency_id',
        compute='_compute_costs',
        help='Budget minus Forecast. Positive = head-room left.',
    )
    remaining = fields.Monetary(
        string='Remaining',
        currency_field='currency_id',
        compute='_compute_costs',
        help='Budget minus Costed (ignores commitments).',
    )
    pct_used = fields.Float(
        string='% of Budget Used',
        compute='_compute_costs',
        help='(Costed + Committed) / Budget. Zero when no budget is set, so a '
             'zero budget never reads as "0% used" and hides the gap.',
    )
    has_budget = fields.Boolean(
        string='Budget Set',
        compute='_compute_costs',
        help='Technical flag: this category has a non-zero budget on this '
             'project. Used to count how much of the project budget is allocated.',
    )

    # ------------------------------------------------------------------
    # Constraint
    # ------------------------------------------------------------------
    _project_category_uniq = models.Constraint(
        'unique (project_id, category_id, company_id)',
        'A project can only have one budget line per developer cost category.',
    )

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    @api.depends(
        'budget_amount',
        'project_id.project_analytic_account_id',
        'category_id',
        'company_id',
    )
    def _compute_costs(self):
        """Costed / committed / forecast / variance / remaining / % used.

        ``costed`` reuses exactly the definition ``property.project`` already
        uses for its total, so the category lines always add back to the project
        figure -- the two cannot disagree. ``committed`` mirrors the project
        commitment query, filtered to this category.

        Batched per project on purpose. The naive version ran two searches per
        row (an analytic-line search and a purchase-order search), which is
        ``2 x rows`` queries on every form open -- 104 queries for the seeded
        52-row matrix, and it grows with every project and category. This version
        groups the rows by project and issues one analytic read and one
        purchase-order read per project, so the cost is ``2 x projects``.

        ``read_group`` cannot group by a path that traverses a compute field
        (``general_account_id.project_cost_category_id``) in Odoo 19, so the
        analytic side is a plain search of the project's cost lines and the
        category split happens in Python. That is one query per project rather
        than one per row, which is the point.
        """
        AnalyticLine = self.env['account.analytic.line']
        PurchaseLine = self.env['purchase.order.line']

        by_project = {}
        for line in self:
            by_project.setdefault(line.project_id.id, []).append(line)

        for project_id, lines in by_project.items():
            project = self.env['property.project'].browse(project_id)
            account = project.project_analytic_account_id

            # Default to zero, then fill in from the ledger. Every field is
            # assigned on every row below, including the no-account branch --
            # a compute that leaves one of its fields unset raises
            # "Compute method failed to assign".
            costed_by_category = {}
            committed_by_category = {}

            if account:
                # One read for every cost line on this project, split by
                # category in Python. ``project_cost_category_id`` is stored on
                # the GL account, so it is readable per line without a join.
                for cost_line in AnalyticLine.search([
                    ('account_id', '=', account.id),
                    ('general_account_id.is_project_cost_account', '=', True),
                ]):
                    category_id = \
                        cost_line.general_account_id.project_cost_category_id.id
                    if category_id:
                        costed_by_category[category_id] = (
                            costed_by_category.get(category_id, 0.0)
                            - cost_line.amount)

                # One read for every commitment on this project, split by
                # category using the project column of each distribution.
                for po_line in PurchaseLine.search([
                    ('distribution_analytic_account_ids', 'in', account.ids),
                    ('order_id.state', 'in', ('purchase', 'done')),
                ]):
                    distribution = po_line.analytic_distribution or {}
                    percentage = distribution.get(str(account.id), 0.0) or 0.0
                    if not percentage:
                        continue
                    amount = po_line.price_subtotal * percentage / 100.0
                    category_id = po_line.project_cost_category_id.id
                    if category_id:
                        committed_by_category[category_id] = (
                            committed_by_category.get(category_id, 0.0) + amount)

            for line in lines:
                costed = costed_by_category.get(line.category_id.id, 0.0)
                committed = committed_by_category.get(line.category_id.id, 0.0)
                budget = line.budget_amount or 0.0
                forecast = costed + committed

                line.costed = costed
                line.committed = committed
                line.forecast = forecast
                line.variance = budget - forecast
                line.remaining = budget - costed
                line.pct_used = (forecast / budget * 100.0) if budget else 0.0
                line.has_budget = bool(budget)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def action_view_analytic_lines(self):
        """Open the ledger lines behind this budget row."""
        self.ensure_one()
        project = self.project_id
        account = project.project_analytic_account_id
        if not account or not self.category_id:
            return {}
        return {
            'type': 'ir.actions.act_window',
            'name': _('Analytic Lines - %s') % self.category_id.display_name,
            'res_model': 'account.analytic.line',
            'view_mode': 'list,form',
            'domain': [
                ('account_id', '=', account.id),
                ('general_account_id.project_cost_category_id', '=',
                 self.category_id.id),
            ],
            'context': {
                'default_account_id': account.id,
                'search_default_group_by_account': 1,
            },
        }