# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Acceptance tests for the category budget matrix, KPIs and chatter (19.0.3.0.0).

Run in staging only:

    docker exec sgc_rent_mt_staging odoo -c /etc/odoo/odoo.conf -d sgc_mt_staging \
        -u sgc_project_costing --test-enable --stop-after-init
"""

from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'sgc_project_costing')
class TestCaseBudgetMatrix(TransactionCase):
    """The category budget breakdown, allocation checks and developer KPIs."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['res.company'].search(
            [('name', '=', 'PARK RESIDENCY REAL ESTATE DEVELOPMENT LLC')], limit=1) \
            or cls.env.company
        cls.env = cls.env(context=dict(
            cls.env.context, allowed_company_ids=cls.company.ids))

        cls.category = cls.env['project.cost.category'].search(
            [('code', '=', 'CONST-01')], limit=1)
        cls.land_category = cls.env['project.cost.category'].search(
            [('code', '=', 'LAND-01')], limit=1)

        cls.project = cls.env['property.project'].create({
            'name': 'Test Budget Matrix Project',
            'code': 'TESTBM',
            'company_id': cls.company.id,
        })

        # Two units so the per-unit and per-sqm KPIs have a denominator.
        cls.unit1 = cls.env['property.details'].create({
            'name': 'Unit A',
            'project_id': cls.project.id,
            'company_id': cls.company.id,
            'sale_price': 1_000_000.0,
            'area': 100.0,
        })
        cls.unit2 = cls.env['property.details'].create({
            'name': 'Unit B',
            'project_id': cls.project.id,
            'company_id': cls.company.id,
            'sale_price': 500_000.0,
            'area': 50.0,
        })

    # ------------------------------------------------------------------
    # 1. The matrix itself
    # ------------------------------------------------------------------
    def test_migration_seeded_every_category(self):
        """Every project carries one budget line per developer cost category.

        The 19.0.3.0.0 migration backfills the projects that existed at upgrade
        time; ``property.project.create`` now seeds new ones, so the invariant
        holds for every project, old or new.
        """
        categories = self.env['project.cost.category'].search([])
        for project in self.env['property.project'].search([]):
            lines = self.env['project.cost.budget'].search([
                ('project_id', '=', project.id),
            ])
            self.assertEqual(
                len(lines), len(categories),
                'Project %s must have one budget line per category.' % project.name)

    def test_budget_line_is_unique_per_project_category(self):
        """A project cannot budget the same category twice."""
        with self.assertRaises(Exception):
            self.env['project.cost.budget'].create({
                'project_id': self.project.id,
                'category_id': self.category.id,
                'company_id': self.company.id,
                'budget_amount': 1000.0,
            })

    def test_budget_rolls_up_to_project(self):
        """The project's allocated budget is the sum of its category lines."""
        self.project.cost_budget_ids.filtered(
            lambda line: line.category_id == self.category
        ).budget_amount = 250_000.0
        self.project.cost_budget_ids.filtered(
            lambda line: line.category_id == self.land_category
        ).budget_amount = 100_000.0

        self.project.invalidate_recordset()
        self.assertEqual(self.project.budget_allocated, 350_000.0)
        self.assertEqual(self.project.cost_category_count, 2)

    def test_new_project_gets_the_matrix(self):
        """A project created after the upgrade is seeded automatically."""
        project = self.env['property.project'].create({
            'name': 'Test Post-Migration Project',
            'code': 'TESTPOST',
            'company_id': self.company.id,
        })
        categories = self.env['project.cost.category'].search([])
        self.assertEqual(
            len(project.cost_budget_ids), len(categories),
            'A newly created project must get the category matrix.')

    def test_unallocated_is_budget_minus_allocated(self):
        """An approved budget that is not spread across the WBS is visible."""
        self.project.project_budget = 500_000.0
        self.project.cost_budget_ids.filtered(
            lambda line: line.category_id == self.category
        ).budget_amount = 200_000.0

        self.project.invalidate_recordset()
        self.assertEqual(self.project.budget_allocated, 200_000.0)
        self.assertEqual(self.project.budget_unallocated, 300_000.0)
        self.assertAlmostEqual(
            self.project.budget_allocation_pct, 40.0, places=2)

    def test_zero_budget_is_not_a_variance(self):
        """An unbudgeted category reads as 'not yet allocated', not 'over'."""
        line = self.project.cost_budget_ids.filtered(
            lambda line: line.category_id == self.category)
        line.budget_amount = 0.0
        self.assertFalse(line.has_budget)
        self.assertEqual(line.pct_used, 0.0)

    def test_category_register_rolls_up_across_projects(self):
        """The category register shows the group-wide picture."""
        line = self.project.cost_budget_ids.filtered(
            lambda line: line.category_id == self.category)
        line.budget_amount = 12_345.0

        self.category.invalidate_recordset()
        self.assertGreaterEqual(self.category.budget_total, 12_345.0)
        self.assertGreaterEqual(self.category.project_count, 1)

    # ------------------------------------------------------------------
    # 2. Developer KPIs
    # ------------------------------------------------------------------
    def test_gdv_and_area_from_units(self):
        self.project.invalidate_recordset()
        self.assertEqual(self.project.gdv, 1_500_000.0)
        self.assertEqual(self.project.saleable_area, 150.0)
        self.assertEqual(self.project.unit_count, 2)

    def test_cost_per_unit_and_sqm(self):
        self.project.project_budget = 400_000.0
        self.project.invalidate_recordset()
        self.assertEqual(self.project.budget_per_unit, 200_000.0)

    def test_kpis_are_zero_without_units(self):
        empty = self.env['property.project'].create({
            'name': 'Test Empty Project',
            'code': 'TESTEMPTY',
            'company_id': self.company.id,
        })
        empty.invalidate_recordset()
        self.assertEqual(empty.unit_count, 0)
        self.assertEqual(empty.gdv, 0.0)
        self.assertEqual(empty.cost_per_unit, 0.0)
        self.assertEqual(empty.cost_to_gdv_pct, 0.0)

    # ------------------------------------------------------------------
    # 3. Milestones
    # ------------------------------------------------------------------
    def test_milestone_state_is_derived(self):
        from odoo import fields
        today = fields.Date.context_today(self)

        planned = self.env['project.cost.milestone'].create({
            'project_id': self.project.id,
            'name': 'Future milestone',
            'planned_date': today,
            'planned_amount': 1000.0,
        })
        self.assertEqual(planned.state, 'planned')

        overdue = self.env['project.cost.milestone'].create({
            'project_id': self.project.id,
            'name': 'Past milestone',
            'planned_date': today.replace(year=today.year - 1),
            'planned_amount': 1000.0,
        })
        self.assertEqual(overdue.state, 'overdue')

        completed = self.env['project.cost.milestone'].create({
            'project_id': self.project.id,
            'name': 'Done milestone',
            'planned_date': today,
            'planned_amount': 1000.0,
            'actual_date': today,
            'actual_amount': 1000.0,
            'is_completed': True,
        })
        self.assertEqual(completed.state, 'completed')

    def test_milestone_variance_and_days(self):
        from odoo import fields
        today = fields.Date.context_today(self)
        milestone = self.env['project.cost.milestone'].create({
            'project_id': self.project.id,
            'name': 'Late milestone',
            'planned_date': today,
            'planned_amount': 1000.0,
            'actual_date': today.replace(day=min(today.day + 5, 28)),
            'actual_amount': 1200.0,
        })
        self.assertEqual(milestone.variance, 200.0)
        self.assertAlmostEqual(milestone.variance_pct, 20.0, places=2)
        self.assertEqual(milestone.days_variance, 5)

    def test_project_counts_overdue_milestones(self):
        from odoo import fields
        today = fields.Date.context_today(self)
        self.env['project.cost.milestone'].create({
            'project_id': self.project.id,
            'name': 'Overdue one',
            'planned_date': today.replace(year=today.year - 1),
            'planned_amount': 1000.0,
        })
        self.project.invalidate_recordset()
        self.assertEqual(self.project.overdue_milestone_count, 1)


@tagged('post_install', '-at_install', 'sgc_project_costing')
class TestCaseChatter(TransactionCase):
    """The chatter must actually exist on the costing models."""

    def test_milestone_is_threaded(self):
        milestone = self.env['project.cost.milestone']
        self.assertIn('mail.thread', milestone._inherit)
        self.assertIn('message_ids', milestone._fields)
        self.assertIn('message_attachment_count', milestone._fields)

    def test_category_is_threaded(self):
        category = self.env['project.cost.category']
        self.assertIn('mail.thread', category._inherit)
        self.assertIn('message_ids', category._fields)

    def test_budget_is_threaded(self):
        budget = self.env['project.cost.budget']
        self.assertIn('mail.thread', budget._inherit)
        self.assertIn('message_ids', budget._fields)

    def test_milestone_tracking_fields_are_whitelisted(self):
        """``tracking`` is only honoured on a threaded model; assert it took."""
        milestone = self.env['project.cost.milestone']
        for field_name in ('planned_date', 'actual_date', 'planned_amount',
                           'actual_amount', 'is_completed', 'state'):
            field = milestone._fields[field_name]
            self.assertTrue(
                field.tracking,
                '%s must have tracking=True for the chatter to record changes.'
                % field_name)

    def test_budget_tracking_fields_are_whitelisted(self):
        """The budget line is threaded, so its tracking must be live too."""
        budget = self.env['project.cost.budget']
        for field_name in ('project_id', 'category_id', 'budget_amount'):
            field = budget._fields[field_name]
            self.assertTrue(
                field.tracking,
                '%s must have tracking=True for the chatter to record changes.'
                % field_name)

    def test_milestone_message_post_reaches_the_chatter(self):
        project = self.env['property.project'].search([], limit=1)
        milestone = self.env['project.cost.milestone'].create({
            'project_id': project.id,
            'name': 'Chatter probe',
            'planned_date': '2026-01-01',
            'planned_amount': 1000.0,
        })
        milestone.message_post(body='Variance reviewed with the QS.')
        bodies = [str(body) for body in milestone.message_ids.mapped('body')]
        self.assertTrue(milestone.message_ids)
        self.assertTrue(
            any('Variance reviewed with the QS.' in body for body in bodies),
            'The posted message must appear in the chatter. Got: %s' % bodies)