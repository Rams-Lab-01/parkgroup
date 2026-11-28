# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Project Costing overlay on ``account.analytic.account``.

Odoo 19 supports multi-column analytic distribution: a distribution key is a
comma-separated tuple of analytic account ids, one per *root plan*. The development
WBS therefore uses three columns:

===================  ===========================  ==============================
Column               Root plan                    One account per
===================  ===========================  ==============================
Project              ``Project`` (existing)        project
Building             ``Development Building``      building / sub-project
Cost category        ``Development Cost Category`` cost category
===================  ===========================  ==============================

A development cost line therefore carries a single distribution such as
``{"4,112,118": 100}`` meaning 100% to project RES, 100% to building 112 and 100%
to category ``CONST-01``. One coding action, three reporting axes -- and no second
sub-ledger to reconcile.
"""

from odoo import api, fields, models


class AccountAnalyticAccountProjectCost(models.Model):
    """WBS dimension flags on analytic accounts."""

    _inherit = 'account.analytic.account'

    dimension_type = fields.Selection(
        [
            ('project', 'Project'),
            ('phase', 'Phase'),
            ('building', 'Building'),
            ('category', 'Cost Category'),
        ],
        string='WBS Dimension',
        default='project',
        required=True,
        help="Which column of the development WBS this analytic account represents. "
             "A line's analytic distribution must carry the project column and the "
             "cost-category column; the building column is optional.",
    )
    is_development_dimension = fields.Boolean(
        string='Development Dimension',
        compute='_compute_is_development_dimension',
        store=True,
        help="Technical flag: this account belongs to the development WBS.",
    )

    @api.depends('dimension_type')
    def _compute_is_development_dimension(self):
        for account in self:
            account.is_development_dimension = bool(account.dimension_type)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @api.model
    def _development_accounts_of_type(self, dimension_type):
        """Analytic accounts used as a given WBS column."""
        return self.search([
            ('dimension_type', '=', dimension_type),
            ('active', '=', True),
        ])

    def _dimension_ids_in_distribution(self, distribution):
        """Return the dimension types present in an analytic distribution.

        ``distribution`` is the raw JSON mapping shipped by Odoo 19:
        ``{"4,112,118": 100}``. Keys may bundle one account per root plan, so every
        id in the key is inspected.
        """
        found = set()
        for key in (distribution or {}):
            for raw in str(key).split(','):
                raw = raw.strip()
                if not raw.lstrip('-').isdigit():
                    continue
                account = self.browse(int(raw)).exists()
                if account:
                    found.add(account.dimension_type)
        return found
