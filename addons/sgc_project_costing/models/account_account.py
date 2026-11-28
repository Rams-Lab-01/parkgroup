# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Project Costing overlay on ``account.account``.

The WIP filter fix
-------------------
Development cost accounts (700001 Land Cost, 700003 Project Cost, 700004 Consultancy
Fee, 700005 Main Construction Cost, 700006 Other Construction Cost, 700007 Other
Consultancy Cost, 700009 Service Charge Cost) are capitalised, so their
``account_type`` is ``asset_non_current``. Project Costing used to aggregate only
``expense``-type accounts, which meant fully-coded development spend still reported
as zero cost.

The fix is deliberately NOT a re-classification. Changing ``account_type`` would
restate the balance sheet and break the IFRS presentation of capitalised WIP. Instead
each account carries an explicit ``is_project_cost_account`` flag which the costing
engine honours *alongside* the expense types. The flag is costing metadata only; the
balance sheet is untouched.
"""

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

# ``account.account.account_type`` values that represent spend. Verified against
# the deployed Odoo 19 selection, which also carries ``expense_other``.
PROJECT_COST_EXPENSE_TYPES = (
    'expense',
    'expense_other',
    'expense_depreciation',
    'expense_direct_cost',
)

# Account types that can never carry project cost.
NON_COST_ACCOUNT_TYPES = ('income', 'income_other', 'equity', 'equity_unaffected')


class AccountAccountProjectCost(models.Model):
    """Development-cost metadata on the chart of accounts."""

    _inherit = 'account.account'

    is_project_cost_account = fields.Boolean(
        string='Count as Project Cost',
        default=False,
        groups='account.group_account_manager',
        help="Include this account in Project Costing aggregation (Costed, "
             "Committed, Certified, Invoiced, Paid, EAC).\n\n"
             "Tick this for capitalised development cost accounts. The account "
             "keeps its own account type, so the balance sheet presentation is "
             "unchanged -- this flag only tells the costing engine that the "
             "spend belongs to a development project.",
    )
    project_cost_category_id = fields.Many2one(
        'project.cost.category',
        string='Developer Cost Category',
        ondelete='restrict',
        index=True,
        help="The WBS cost category this account feeds (Land, Main Construction, "
             "Consultancy, ...). Required for any account flagged as project cost.",
    )
    project_cost_allocation_basis = fields.Selection(
        [
            ('direct', 'Direct to Project'),
            ('gfa', 'Pro-rata Gross Floor Area'),
            ('nsa', 'Pro-rata Net Sellable Area'),
            ('units', 'Pro-rata Unit Count'),
            ('equal', 'Equal Split'),
            ('manual', 'Manual Allocation'),
        ],
        string='Shared Cost Allocation',
        default='direct',
        help="How this cost is spread across the buildings of a project when it "
             "is a shared cost (enabling works, infrastructure, overheads).",
    )
    project_cost_treatment = fields.Selection(
        [
            ('capitalized', 'Capitalised (WIP)'),
            ('expensed', 'Expensed (Direct Cost)'),
        ],
        string='Accounting Treatment',
        default='capitalized',
        help="Policy flag recording the treatment approved by the CFO and the "
             "external auditor. It does not change the account type.",
    )

    # ------------------------------------------------------------------
    # Constraints
    # ------------------------------------------------------------------
    @api.constrains('is_project_cost_account', 'project_cost_category_id')
    def _check_project_cost_category(self):
        """A flagged account must be categorised, and never be a revenue account."""
        for account in self:
            if account.is_project_cost_account and not account.project_cost_category_id:
                raise ValidationError(_(
                    'Account %(account)s (%(code)s) is flagged as project cost but has '
                    'no developer cost category. Every project cost account must map '
                    'to exactly one WBS category.'
                ) % {
                    'account': account.display_name,
                    'code': account.code or '-',
                })
            if (account.project_cost_category_id
                    and account.account_type in NON_COST_ACCOUNT_TYPES):
                raise ValidationError(_(
                    'Account %(account)s is a %(type)s account and cannot be mapped to '
                    'a developer cost category. Revenue and equity lines are never '
                    'project cost -- a customer credit note posts a debit to an income '
                    'account and would otherwise be counted as spend.'
                ) % {
                    'account': account.display_name,
                    'type': account.account_type,
                })

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _is_development_cost_account(self):
        """True when the account carries development cost for Project Costing.

        The costing predicate: an explicit flag OR one of the expense account types.
        Never a sign test -- revenue credit notes are debits to income accounts.
        """
        self.ensure_one()
        return bool(self.sudo().is_project_cost_account) or (
            self.account_type in PROJECT_COST_EXPENSE_TYPES
        )
