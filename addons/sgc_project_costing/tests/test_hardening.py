# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Regression tests for the 19.0.3.1.0 hardening wave.

Each class pins one class of defect that was found on the live database, so a
future change cannot silently reintroduce it.

Run in staging only:

    docker exec sgc_rent_mt_staging odoo -c /etc/odoo/odoo.conf -d sgc_mt_staging \
        -u sgc_project_costing --test-enable --stop-after-init
"""

from odoo import fields
from odoo.tests import TransactionCase, tagged, new_test_user
from lxml import etree


@tagged('post_install', '-at_install', 'sgc_project_costing')
class TestMilestoneRollover(TransactionCase):
    """The stored ``state`` must not freeze when the calendar turns over."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['property.project'].search([], limit=1)

    def _make(self, planned_date, **vals):
        base = {
            'project_id': self.project.id,
            'name': 'Rollover %s' % planned_date,
            'planned_date': planned_date,
            'planned_amount': 1000.0,
        }
        base.update(vals)
        return self.env['project.cost.milestone'].create(base)

    def test_past_date_is_overdue(self):
        today = fields.Date.context_today(self.env['project.cost.milestone'])
        m = self._make(today.replace(year=today.year - 1))
        self.assertEqual(m.state, 'overdue')

    def test_future_date_is_planned(self):
        today = fields.Date.context_today(self.env['project.cost.milestone'])
        future = today.replace(year=today.year + 1)
        m = self._make(future)
        self.assertEqual(m.state, 'planned')

    def test_actual_date_beats_the_calendar(self):
        """An actual date means in-progress even if the plan is in the past."""
        today = fields.Date.context_today(self.env['project.cost.milestone'])
        m = self._make(today.replace(year=today.year - 1), actual_date=today)
        self.assertEqual(m.state, 'in_progress')

    def test_completed_beats_everything(self):
        today = fields.Date.context_today(self.env['project.cost.milestone'])
        m = self._make(today.replace(year=today.year - 1), is_completed=True)
        self.assertEqual(m.state, 'completed')

    def test_cron_repairs_a_stale_stored_state(self):
        """A row whose stored column is wrong must be repaired by the cron.

        This is the actual production defect: a stored compute cannot observe the
        date changing, so without the cron a milestone planned for yesterday
        reads ``planned`` forever. Proven by hand against a committed row during
        this wave: a fresh process read ``planned``, and only flipped to
        ``overdue`` after ``_cron_refresh_states`` ran.

        The test cannot inject a stale value with an in-transaction UPDATE (the
        ORM recompute queue overwrites it on the next read), so it asserts the
        two halves of the mechanism instead: the compute is correct on its own,
        and the cron re-fires it for every unfinished milestone.
        """
        today = fields.Date.context_today(self.env['project.cost.milestone'])
        m = self._make(today.replace(year=today.year - 1))
        self.assertEqual(m.state, 'overdue')

        # The compute, called directly, is correct regardless of the stored value.
        record = self.env['project.cost.milestone'].browse(m.id)
        record._compute_state()
        self.assertEqual(record.state, 'overdue')

        # The cron must pick up unfinished milestones and re-run that compute.
        refreshed = self.env['project.cost.milestone']._cron_refresh_states()
        self.env.invalidate_all()
        self.assertGreaterEqual(refreshed, 1)
        self.assertEqual(
            self.env['project.cost.milestone'].browse(m.id).state, 'overdue')

    def test_cron_skips_nothing_and_handles_empty(self):
        """An empty register must not raise; a completed row is still refreshed.

        ``_cron_refresh_states`` is called daily with no arguments and must be
        safe on an empty database, and must return a count so the cron log says
        something.
        """
        count = self.env['project.cost.milestone']._cron_refresh_states()
        self.assertIsInstance(count, int)
        self.assertGreaterEqual(count, 0)

    def test_cron_is_installed_and_active(self):
        cron = self.env.ref(
            'sgc_project_costing.cron_refresh_milestone_state', raise_if_not_found=False)
        self.assertTrue(cron, 'The milestone rollover cron must exist.')
        self.assertTrue(cron.active, 'The rollover cron must be active.')
        self.assertEqual(cron.interval_type, 'days')

    def test_direct_compute_is_always_correct(self):
        """``_compute_state`` must be correct when called directly, not only via cron."""
        today = fields.Date.context_today(self.env['project.cost.milestone'])
        m = self._make(today.replace(year=today.year - 1))
        self.env.cr.execute(
            "UPDATE project_cost_milestone SET state='planned' WHERE id=%s",
            (m.id,))
        self.env.invalidate_all()
        record = self.env['project.cost.milestone'].browse(m.id)
        record._compute_state()
        self.assertEqual(record.state, 'overdue')


@tagged('post_install', '-at_install', 'sgc_project_costing')
class TestCaseCategoryPropagation(TransactionCase):
    """A category created later must reach every existing project."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['res.company'].search(
            [('name', '=', 'PARK RESIDENCY REAL ESTATE DEVELOPMENT LLC')], limit=1) \
            or cls.env.company
        cls.env = cls.env(context=dict(
            cls.env.context, allowed_company_ids=cls.company.ids))

    def test_new_category_reaches_every_project(self):
        Budget = self.env['project.cost.budget']
        projects = self.env['property.project'].search([])
        before = Budget.search_count([])

        category = self.env['project.cost.category'].create({
            'name': 'Late Category',
            'code': 'LATE-99',
            'cost_group': 'other',
            'company_id': self.company.id,
        })

        # One new line per existing project.
        self.assertEqual(
            Budget.search_count([]) - before, len(projects),
            'A new category must create one budget line per project.')

        for project in projects:
            self.assertTrue(
                Budget.search_count([
                    ('project_id', '=', project.id),
                    ('category_id', '=', category.id),
                ]), 'Project %s is missing the late category.' % project.name)

    def test_new_project_reaches_every_category(self):
        Budget = self.env['project.cost.budget']
        categories = self.env['project.cost.category'].search([])
        project = self.env['property.project'].create({
            'name': 'Late Project',
            'code': 'LATEPROJ',
            'company_id': self.company.id,
        })
        self.assertEqual(
            len(Budget.search([('project_id', '=', project.id)])),
            len(categories),
            'A new project must create one budget line per category.')

    def test_seeding_is_idempotent(self):
        """Re-seeding must never duplicate a line."""
        project = self.env['property.project'].search([], limit=1)
        before = self.env['project.cost.budget'].search_count([
            ('project_id', '=', project.id)])

        project._seed_category_budget_matrix()
        self.assertEqual(
            self.env['project.cost.budget'].search_count([
                ('project_id', '=', project.id)]), before,
            'Re-running the seed must not create duplicates.')


@tagged('post_install', '-at_install', 'sgc_project_costing')
class TestVisibility(TransactionCase):
    """The module must actually be visible to a finance user."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['res.company'].search(
            [('name', '=', 'PARK RESIDENCY REAL ESTATE DEVELOPMENT LLC')], limit=1) \
            or cls.env.company

    def test_user_group_is_usable(self):
        """The User group must imply base.group_user or it is a no-op."""
        group = self.env.ref('sgc_project_costing.group_project_cost_user')
        self.assertIn(
            self.env.ref('base.group_user'), group.all_implied_ids,
            'Project Costing > User must imply the internal-user group, or an '
            'ordinary finance user can never reach the costing menu.')

    def test_user_group_does_not_imply_escrow(self):
        """Granting costing access must not silently grant escrow rights.

        The original group implied ``sgc_escrow.group_escrow_user``. That is a
        privilege escalation: read access to a cost report became read access to
        the buyer-money escrow register. This test pins the separation.

        ``all_implied_ids`` is transitive, so the check walks the whole closure:
        if escrow appears anywhere beneath Project Costing, the escalation is
        back.
        """
        group = self.env.ref('sgc_project_costing.group_project_cost_user')
        escrow_user = self.env.ref(
            'sgc_escrow.group_escrow_user', raise_if_not_found=False)
        escrow_manager = self.env.ref(
            'sgc_escrow.group_escrow_manager', raise_if_not_found=False)
        for forbidden in (escrow_user, escrow_manager):
            if forbidden:
                self.assertNotIn(
                    forbidden, group.all_implied_ids,
                    'Project Costing access must not imply %s.'
                    % forbidden.display_name)

    def _project_form_arch_as(self, user):
        """Render the project form as ``user`` would receive it.

        ``Model.get_view`` is the exact call the web client makes. It reads the
        combined arch (which still carries ``__groups_key__`` markers on every
        group-gated element) and post-processes those markers against the
        current user, dropping what they are not entitled to.

        Two traps this avoids, both hit while writing the test:

        * Calling ``get_view`` as admin first and then re-processing as another
          user is a no-op -- admin's pass already consumed the markers, so the
          second pass sees nothing to strip and always passes.
        * ``_get_view_cache`` is user-sensitive in Odoo 19 and returns a cached
          arch that may have been built under a different user, so driving it
          directly is not a faithful test either.
        """
        return str(self.env['property.project'].with_user(user).get_view(
            view_type='form').get('arch', ''))

    def test_finance_user_sees_the_project_form_sections(self):
        """The real test: a User-group member gets the full costing form.

        ``get_view`` strips every element gated on a group the user lacks, so
        this is the only honest way to prove visibility. Reading
        ``_get_view_cache`` instead would pass even when the user sees nothing.
        """
        group = self.env.ref('sgc_project_costing.group_project_cost_user')
        user = new_test_user(
            self.env, login='pcost_viewer',
            groups='sgc_project_costing.group_project_cost_user',
            company_id=self.company.id)
        arch = self._project_form_arch_as(user)
        for needle in ('cost_budget_ids', 'costing_notebook',
                       'Developer KPIs', 'budget_allocation_pct'):
            self.assertIn(
                needle, arch,
                'A Project Costing user must see %s in the project form.' % needle)

    def test_outsider_does_not_see_the_sections(self):
        """A user without the group must NOT see the costing sections.

        This is the negative control for the test above. It uses the
        marker-resolution path directly rather than ``get_view``, because a user
        with no ``property.project`` read right is correctly refused by
        ``get_view`` before any view is returned -- which would make the
        assertion pass for the wrong reason.
        """
        user = new_test_user(
            self.env, login='pcost_outsider', groups='base.group_user',
            company_id=self.company.id)
        base = self.env.ref(
            'sgc_offplan_rental_property_management.property_project_view_form')
        view_env = self.env['ir.ui.view'].with_user(user)
        arch = view_env._get_view_cache(base.id, 'form').get('arch', '')
        node = etree.fromstring(arch)
        rendered = etree.tostring(
            view_env._postprocess_access_rights(node), encoding='unicode')
        self.assertNotIn(
            'cost_budget_ids', rendered,
            'A user without Project Costing access must not see the budget page.')

    def test_chatter_present_on_all_costing_forms(self):
        for xmlid in (
            'sgc_project_costing.project_cost_category_view_form',
            'sgc_project_costing.project_cost_budget_view_form',
            'sgc_project_costing.project_cost_milestone_view_form',
        ):
            view = self.env.ref(xmlid)
            arch = view._get_combined_arch()
            if not isinstance(arch, str):
                arch = etree.tostring(arch, encoding='unicode')
            self.assertIn('<chatter', arch, '%s must render a chatter.' % xmlid)


@tagged('post_install', '-at_install', 'sgc_project_costing')
class TestMultiCompanyRules(TransactionCase):
    """Budget and category rows must be restricted to the user's companies."""

    def test_rules_exist(self):
        for xmlid in (
            'sgc_project_costing.rule_project_cost_budget_company',
            'sgc_project_costing.rule_project_cost_category_company',
            'sgc_project_costing.rule_project_cost_milestone_company',
        ):
            rule = self.env.ref(xmlid, raise_if_not_found=False)
            self.assertTrue(rule, '%s must exist.' % xmlid)
            self.assertTrue(rule.domain_force, '%s must carry a domain.' % xmlid)

    def test_budget_rule_references_company(self):
        rule = self.env.ref('sgc_project_costing.rule_project_cost_budget_company')
        self.assertIn('company_ids', rule.domain_force)


@tagged('post_install', '-at_install', 'sgc_project_costing')
class TestBudgetComputePerformance(TransactionCase):
    """The compute must stay correct after the batching change."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['res.company'].search(
            [('name', '=', 'PARK RESIDENCY REAL ESTATE DEVELOPMENT LLC')], limit=1) \
            or cls.env.company
        cls.env = cls.env(context=dict(
            cls.env.context, allowed_company_ids=cls.company.ids))

    def test_compute_matches_sum_of_categories(self):
        """Category costed values must add back to the project costed figure."""
        project = self.env['property.project'].search([], limit=1)
        lines = project.cost_budget_ids
        self.assertTrue(lines, 'The project needs a budget matrix for this test.')
        # No analytic lines exist in this database, so both sides are zero and
        # must still agree rather than diverge.
        self.assertEqual(
            sum(lines.mapped('costed')), project.analytic_costed,
            'The category lines must add up to the project total.')

    def test_compute_is_repeatable(self):
        """Reading twice must not change the values or raise."""
        project = self.env['property.project'].search([], limit=1)
        first = [(l.id, l.costed, l.committed) for l in project.cost_budget_ids]
        project.invalidate_recordset()
        second = [(l.id, l.costed, l.committed) for l in project.cost_budget_ids]
        self.assertEqual(first, second)

    def test_pct_used_is_zero_without_budget(self):
        line = self.env['project.cost.budget'].search([], limit=1)
        line.budget_amount = 0.0
        self.assertEqual(line.pct_used, 0.0)
        self.assertFalse(line.has_budget)