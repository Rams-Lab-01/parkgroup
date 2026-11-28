# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Project Costing overlay on ``account.move.line``.

Two jobs:

1. Derive the developer cost category of a line from its GL account, so the user
   codes the category once (on the chart of accounts) and every posting inherits it.
2. Enforce a complete analytic distribution on development cost lines, whatever the
   document type: vendor bill, vendor credit note or manual journal.
"""

from odoo import _, api, fields, models

from . import analytic_guard


class AccountMoveLineProjectCost(models.Model):
    """Cost category + analytic guard on journal lines."""

    _inherit = 'account.move.line'

    project_cost_category_id = fields.Many2one(
        'project.cost.category',
        string='Developer Cost Category',
        compute='_compute_project_cost_category',
        store=True,
        readonly=True,
        index=True,
        help="Derived from the GL account. Every development cost account maps to "
             "exactly one developer cost category.",
    )
    requires_analytic_distribution = fields.Boolean(
        string='Analytic Required',
        compute='_compute_requires_analytic_distribution',
        store=True,
        help="Technical flag: this line posts to a development cost account and "
             "therefore needs a project and cost-category analytic distribution.",
    )

    # ------------------------------------------------------------------
    # Compute
    # ------------------------------------------------------------------
    @api.depends('account_id')
    def _compute_project_cost_category(self):
        for line in self:
            line.project_cost_category_id = (
                line.account_id.project_cost_category_id.id or False
            )

    @api.depends('account_id')
    def _compute_requires_analytic_distribution(self):
        for line in self:
            line.requires_analytic_distribution = bool(
                line.account_id.sudo().is_project_cost_account
            )

    # ------------------------------------------------------------------
    # Guard
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._check_project_cost_analytic()
        return lines

    def write(self, vals):
        result = super().write(vals)
        if 'account_id' in vals or 'analytic_distribution' in vals:
            self._check_project_cost_analytic()
        return result

    def _check_project_cost_analytic(self):
        """Raise (or warn) when a development cost line is not fully distributed."""
        if self.env.context.get('skip_project_cost_analytic_check'):
            return True
        analytic_guard.check_analytic_distribution(self.env, self)
        return True
