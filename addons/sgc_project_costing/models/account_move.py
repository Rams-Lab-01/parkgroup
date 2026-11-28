# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Project Costing overlay on ``account.move``.

The move-level projection of the project. Today only a handful of vendor bills carry
a ``project_id``; the rest of the development spend sits on the ledger with no project
tag at all. This overlay derives the project from the analytic distribution, so the
project tag follows the coding rather than the discipline of the person posting.
"""

from odoo import _, api, models

_PROJECT_SYNC_KEY = 'sgc_project_costing_skip_project_sync'


class AccountMoveProjectCost(models.Model):
    """Derive and keep ``project_id`` aligned with the analytic distribution."""

    _inherit = 'account.move'

    @api.model_create_multi
    def create(self, vals_list):
        moves = super().create(vals_list)
        moves._sync_project_from_analytic()
        return moves

    def write(self, vals):
        result = super().write(vals)
        if 'line_ids' in vals or 'analytic_distribution' in vals:
            self._sync_project_from_analytic()
        return result

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _sync_project_from_analytic(self):
        """Set ``project_id`` from the project column of the analytic distribution.

        Only when the move is untagged and every project-coded line points at the
        same project. A move spanning two projects stays untagged on purpose: it is
        a coding decision, not a guess.
        """
        if self.env.context.get(_PROJECT_SYNC_KEY):
            return True
        AnalyticAccount = self.env['account.analytic.account']
        for move in self:
            if move.project_id:
                continue
            project_analytic_ids = set()
            for line in move.line_ids:
                for key in (line.analytic_distribution or {}):
                    for raw in str(key).split(','):
                        raw = raw.strip()
                        if not raw.lstrip('-').isdigit():
                            continue
                        account = AnalyticAccount.browse(int(raw)).exists()
                        if account and account.dimension_type == 'project':
                            project_analytic_ids.add(account.id)
            if len(project_analytic_ids) != 1:
                continue
            analytic_account = AnalyticAccount.browse(project_analytic_ids.pop())
            project = self.env['property.project'].search(
                [('project_analytic_account_id', '=', analytic_account.id)], limit=1)
            if not project:
                continue
            move.with_context(**{_PROJECT_SYNC_KEY: True}).write({
                'project_id': project.id,
            })
        return True
