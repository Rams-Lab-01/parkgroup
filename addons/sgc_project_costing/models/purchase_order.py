# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Project Costing overlay on ``purchase.order`` and ``purchase.order.line``.

A purchase order is a commitment. If it is not coded to a project and a cost category
at confirmation, the commitment is invisible to the cost report and the estimate-to-
complete calculation is built on sand. The commitment is therefore gated at confirm
time, which is the last moment the buyer can still correct the line.
"""

from odoo import _, api, fields, models

from . import analytic_guard


class PurchaseOrderProjectCost(models.Model):
    """Commitment guard on purchase orders."""

    _inherit = 'purchase.order'

    def _action_confirm(self):
        """Confirm the order only when its development lines are properly coded."""
        for order in self:
            order.order_line._check_project_cost_analytic()
        return super()._action_confirm()


class PurchaseOrderLineProjectCost(models.Model):
    """Cost coding on purchase order lines."""

    _inherit = 'purchase.order.line'

    project_cost_category_id = fields.Many2one(
        'project.cost.category',
        string='Developer Cost Category',
        index=True,
        help="The WBS cost category this commitment belongs to.",
    )
    is_development_cost = fields.Boolean(
        string='Development Cost',
        default=False,
        help="Tick for development spend. The line must then carry a project and "
             "cost-category analytic distribution before the order can be confirmed.",
    )
    project_id = fields.Many2one(
        'property.project',
        string='Project',
        related='order_id.project_id',
        store=True,
        index=True,
    )

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._check_project_cost_analytic()
        return lines

    def write(self, vals):
        result = super().write(vals)
        if 'analytic_distribution' in vals or 'is_development_cost' in vals \
                or 'project_cost_category_id' in vals:
            self._check_project_cost_analytic()
        return result

    def _check_project_cost_analytic(self):
        """Enforce the analytic distribution on development cost commitments.

        Purchase order lines carry no GL account, so the account-based predicate
        cannot be used here. The rule is applied through the cost category: a line
        flagged as development cost, or carrying a developer cost category, must
        have a distribution that covers both the project column and the cost
        category column.
        """
        if self.env.context.get('skip_project_cost_analytic_check'):
            return True
        development_lines = self.filtered(
            lambda line: line.is_development_cost or line.project_cost_category_id
        )
        if not development_lines:
            return True

        AnalyticAccount = self.env['account.analytic.account']
        reasons = {}
        for line in development_lines:
            distribution = line.analytic_distribution or {}
            dimensions = AnalyticAccount._dimension_ids_in_distribution(distribution)
            if not distribution:
                reasons[line.id] = 'no analytic distribution'
            elif 'project' not in dimensions or 'category' not in dimensions:
                reasons[line.id] = 'project and cost category dimensions required'
        if not reasons:
            return True

        return analytic_guard.check_analytic_distribution(
            self.env,
            development_lines,
            document_label='Purchase order commitments',
            reasons=reasons,
        )
