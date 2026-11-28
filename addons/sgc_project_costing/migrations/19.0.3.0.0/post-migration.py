# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Post-migration for ``sgc_project_costing`` 19.0.3.0.0 -- category budget matrix.

What it does
------------
Creates one ``project.cost.budget`` row per ``(project, developer cost category)``
pair, with a zero budget.

Why seed zeros instead of leaving the table empty
-------------------------------------------------
The whole point of the category breakdown is that the controller can see, for
every project, which categories have an approved budget and which do not. An
empty table says nothing; a full matrix of zeros says "here are the thirteen
buckets, none of them funded yet" -- which is the actual state of every project
in this database and is exactly the gap the P0.3 wave exists to close.

The seed is deliberately idempotent and additive:

* it never overwrites an existing budget (a re-run must not destroy work);
* it never posts anything and touches no journal entry;
* a project with no analytic account still gets its matrix, so the rows are
  there waiting when the analytic account is created.

Rollback is a code-only rollback plus ``DELETE FROM project_cost_budget``; the
rows carry no financial data of their own.
"""

import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """Entry point called by Odoo when the module is upgraded."""
    if not version:
        return

    env = api.Environment(cr, SUPERUSER_ID, {})
    Project = env['property.project']

    projects = Project.search([])
    if not projects:
        _logger.info(
            "sgc_project_costing 19.0.3.0.0: no projects, nothing to seed.")
        return

    # Delegate to the model helper so the migration and the create() hook can
    # never drift apart: one definition of "what the matrix looks like".
    Budget = env['project.cost.budget']
    before = Budget.search_count([])
    projects._seed_category_budget_matrix()
    created = Budget.search_count([]) - before

    if created:
        _logger.info(
            "sgc_project_costing 19.0.3.0.0: seeded %d zero-budget category "
            "line(s) across %d project(s).", created, len(projects))
    else:
        _logger.info(
            "sgc_project_costing 19.0.3.0.0: category budget matrix already "
            "complete, nothing to seed.")

    _logger.info("sgc_project_costing 19.0.3.0.0: post-migration complete.")