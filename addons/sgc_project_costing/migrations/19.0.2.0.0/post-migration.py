# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Post-migration for ``sgc_project_costing`` 19.0.2.0.0 -- accounting foundation.

What it does
------------
1. Flags the development cost accounts with ``is_project_cost_account`` and maps each
   one to its developer cost category. The chart of accounts is *shared* across
   companies with company-dependent codes, so the mapping is resolved in Python from
   the raw ``code_store`` JSON rather than in XML: one account row can carry a code
   for several companies, and each company owns its own row for the same chart.

2. Marks the four existing project analytic accounts as the ``project`` dimension of
   the development WBS.

3. Backfills a cost-category analytic account for any developer cost category that
   does not have one yet (the XML data file creates them, this is the safety net).

What it deliberately does NOT do
--------------------------------
* It does not change a single ``account_type``. The balance sheet presentation of
  capitalised development cost is untouched; the flag is costing metadata only.
* It does not re-state, re-date or re-classify any journal entry.
* It does not post anything. The existing 16,362 moves and 36,672 lines are untouched,
  so the historic cost position stays exactly as it is until the analytic clean-up
  wave (P0.2) posts the missing distributions.
"""

import json
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

# GL code -> developer cost category code.
#   LAND-01    Land & Acquisition
#   LAND-02    DLD Transfer & Title Fees (the DLD fee account is a liability, so it
#               is NOT flagged as project cost -- it is capitalised into land cost at
#               posting time, which is an accounting-policy decision still open in
#               open_decisions.md item 5)
#   INFRA-01   Infrastructure & Enabling Works
#   CONS-01    Consultancy & Design
#   CONS-02    Supervision & QS Consultancy
#   CONST-01   Main Construction
#   AUTH-01    Authority Fees & Permits
#   OTHER-01   Other Project Cost
CODE_CATEGORY_MAP = {
    '700001': 'LAND-01',
    '700003': 'OTHER-01',
    '700004': 'CONS-01',
    '700005': 'CONST-01',
    '700006': 'INFRA-01',
    '700007': 'CONS-02',
    '700009': 'INFRA-01',
    '700010': 'AUTH-01',
}

# Accounts that are NOT flagged even though they sit next to the cost accounts.
# They are listed here so the decision is auditable rather than implicit.
EXCLUDED_CODES = {
    '500016': 'DLD Fee - liability, capitalised into land cost at posting time',
    '230020': 'Construction Retention Payable - a liability, not a cost',
}


def _code_matrix(cr):
    """Return ``[(account_id, company_id, code), ...]`` from the raw code store.

    ``code_store`` is a company-dependent field backed by a jsonb column. The
    driver returns it already decoded as a ``dict`` on some paths and as the raw
    ``str`` on others, so both shapes are accepted -- reading only ``str`` would
    silently skip every account.
    """
    cr.execute("SELECT id, code_store FROM account_account")
    rows = []
    for account_id, code_store in cr.fetchall():
        if not code_store:
            continue
        if isinstance(code_store, dict):
            codes = code_store
        else:
            try:
                codes = json.loads(code_store)
            except (TypeError, ValueError):
                continue
        if not isinstance(codes, dict):
            continue
        for company_id, code in codes.items():
            if code:
                try:
                    company_id = int(company_id)
                except (TypeError, ValueError):
                    continue
                rows.append((account_id, company_id, code))
    return rows


def migrate(cr, version):
    """Entry point called by Odoo when the module is upgraded."""
    if not version:
        return

    env = api.Environment(cr, SUPERUSER_ID, {})
    Account = env['account.account']
    Category = env['project.cost.category']
    AnalyticAccount = env['account.analytic.account']

    categories = {category.code: category for category in Category.search([])}
    missing_categories = sorted(
        {code for code in CODE_CATEGORY_MAP.values() if code not in categories})
    if missing_categories:
        _logger.warning(
            "sgc_project_costing 19.0.2.0.0: cost categories not found, account "
            "flagging skipped for them: %s", ', '.join(missing_categories))

    # ── 1. Flag the development cost accounts ────────────────────────────────
    flagged = []
    for account_id, company_id, code in _code_matrix(cr):
        category_code = CODE_CATEGORY_MAP.get(code)
        if not category_code:
            continue
        category = categories.get(category_code)
        if not category:
            continue
        account = Account.browse(account_id).exists()
        if not account:
            continue
        if account.is_project_cost_account \
                and account.project_cost_category_id == category:
            continue
        account.write({
            'is_project_cost_account': True,
            'project_cost_category_id': category.id,
        })
        flagged.append((account_id, company_id, code, category_code))

    _logger.info(
        "sgc_project_costing 19.0.2.0.0: flagged %d development cost account "
        "rows (company, code, category).", len(flagged))
    for account_id, company_id, code, category_code in flagged:
        _logger.info("    account %s (company %s) code %s -> %s",
                     account_id, company_id, code, category_code)

    for code, reason in sorted(EXCLUDED_CODES.items()):
        _logger.info("    account code %s deliberately NOT flagged: %s", code, reason)

    # ── 2. Mark the project column of the WBS ───────────────────────────────
    project_plan = env['account.analytic.plan'].search(
        [('name', '=', 'Project')], limit=1)
    project_accounts = AnalyticAccount.search([
        ('plan_id', '=', project_plan.id),
    ]) if project_plan else AnalyticAccount
    to_mark = project_accounts.filtered(
        lambda a: a.dimension_type != 'project')
    if to_mark:
        to_mark.write({'dimension_type': 'project'})
    _logger.info(
        "sgc_project_costing 19.0.2.0.0: %d project analytic account(s) marked "
        "as the 'project' dimension (%d already set).",
        len(to_mark), len(project_accounts) - len(to_mark))

    # ── 3. Safety net: every category has an analytic account ───────────────
    plan = env['account.analytic.plan'].search(
        [('name', '=', 'Development Cost Category')], limit=1)
    if plan:
        existing = {
            account.code: account
            for account in AnalyticAccount.search([('plan_id', '=', plan.id)])
        }
        created = []
        for code, category in categories.items():
            if code in existing:
                continue
            account = AnalyticAccount.create({
                'name': category.name,
                'code': code,
                'plan_id': plan.id,
                'company_id': category.company_id.id,
                'dimension_type': 'category',
            })
            created.append(code)
        if created:
            _logger.info(
                "sgc_project_costing 19.0.2.0.0: created %d missing cost category "
                "analytic account(s): %s", len(created), ', '.join(created))

    _logger.info("sgc_project_costing 19.0.2.0.0: post-migration complete.")
