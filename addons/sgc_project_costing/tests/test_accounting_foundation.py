# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Acceptance tests for the accounting & analytic foundation (P0.1 + P0.2).

Run in staging only:

    docker exec sgc_rent_mt_staging odoo -c /etc/odoo/odoo.conf -d sgc_mt_staging \
        -u sgc_project_costing --test-enable --stop-after-init
"""

from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'sgc_project_costing')
class TestAccountingFoundation(TransactionCase):
    """The WIP filter fix, the taxonomy, and analytic enforcement."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['res.company'].search(
            [('name', '=', 'PARK RESIDENCY REAL ESTATE DEVELOPMENT LLC')], limit=1) \
            or cls.env.company
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids))

        cls.category = cls.env['project.cost.category'].search(
            [('code', '=', 'CONST-01')], limit=1)
        cls.land_category = cls.env['project.cost.category'].search(
            [('code', '=', 'LAND-01')], limit=1)

        # A capitalised development cost account and a revenue account.
        cls.cost_account = cls.env['account.account'].create({
            'name': 'Test Main Construction Cost',
            'code': '799901',
            'account_type': 'asset_non_current',
            'is_project_cost_account': True,
            'project_cost_category_id': cls.category.id,
        })
        cls.revenue_account = cls.env['account.account'].create({
            'name': 'Test Sales Revenue',
            'code': '799902',
            'account_type': 'income',
        })

        cls.analytic_project = cls.env['account.analytic.account'].create({
            'name': 'Test Project Column',
            'code': 'TESTPJ',
            'plan_id': cls.env['account.analytic.plan'].search(
                [('name', '=', 'Project')], limit=1).id,
            'dimension_type': 'project',
        })
        cls.analytic_category = cls.env['account.analytic.account'].create({
            'name': 'Test Category Column',
            'code': 'TESTCAT',
            'plan_id': cls.env['account.analytic.plan'].search(
                [('name', '=', 'Development Cost Category')], limit=1).id,
            'dimension_type': 'category',
        })

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _set_mode(self, mode):
        self.env['ir.config_parameter'].sudo().set_param(
            'sgc_project_costing.analytic_enforcement', mode)

    def _bill_line(self, account, distribution=None, **kwargs):
        # Odoo 19 expects x2many create values as (0, 0, {...}) commands: the core
        # ``account.move.create`` walks ``line_ids`` expecting an indexable command.
        return (0, 0, {
            'account_id': account.id,
            'name': 'Test cost line',
            'display_type': 'product',
            'quantity': 1,
            'price_unit': 1000.0,
            'analytic_distribution': distribution if distribution is not None else {},
            **kwargs,
        })

    def _vendor_bill(self, lines):
        # ``invoice_line_ids``, ``journal_line_ids`` and ``line_ids`` share the same
        # inverse in Odoo 19, so invoice lines are written through ``line_ids`` with
        # an explicit ``display_type``.
        return self.env['account.move'].create({
            'move_type': 'in_invoice',
            'partner_id': self.env['res.partner'].search([], limit=1).id,
            'invoice_date': '2026-01-15',
            'line_ids': [self._bill_line(**line) for line in lines],
        })

    # ------------------------------------------------------------------
    # 1. Flag and taxonomy
    # ------------------------------------------------------------------
    def test_flag_requires_category(self):
        """A flagged account without a category is refused."""
        with self.assertRaises(ValidationError):
            self.env['account.account'].create({
                'name': 'Test Uncategorized Cost',
                'code': '799903',
                'account_type': 'asset_non_current',
                'is_project_cost_account': True,
            })

    def test_revenue_account_cannot_be_categorised(self):
        """Revenue is never project cost -- a credit note must not become spend."""
        with self.assertRaises(ValidationError):
            self.env['account.account'].create({
                'name': 'Test Revenue Mapped',
                'code': '799904',
                'account_type': 'income',
                'project_cost_category_id': self.category.id,
            })

    def test_account_type_is_not_changed(self):
        """The flag must not re-classify the balance sheet."""
        self.assertEqual(self.cost_account.account_type, 'asset_non_current')
        self.assertTrue(self.cost_account.is_project_cost_account)
        self.assertEqual(self.cost_account.project_cost_category_id, self.category)

    def test_cost_predicate(self):
        self.assertTrue(self.cost_account._is_development_cost_account())
        self.assertFalse(self.revenue_account._is_development_cost_account())

    # ------------------------------------------------------------------
    # 2. Analytic enforcement
    # ------------------------------------------------------------------
    def test_strict_mode_blocks_missing_distribution(self):
        self._set_mode('strict')
        with self.assertRaises(ValidationError):
            self._vendor_bill([{'account': self.cost_account}])

    def test_strict_mode_blocks_partial_distribution(self):
        """Project column without the category column is not enough."""
        self._set_mode('strict')
        with self.assertRaises(ValidationError):
            self._vendor_bill([{
                'account': self.cost_account,
                'distribution': {str(self.analytic_project.id): 100},
            }])

    def test_strict_mode_accepts_complete_distribution(self):
        self._set_mode('strict')
        bill = self._vendor_bill([{
            'account': self.cost_account,
            'distribution': {
                '%s,%s' % (self.analytic_project.id, self.analytic_category.id): 100,
            },
        }])
        self.assertEqual(bill.move_type, 'in_invoice')
        line = bill.invoice_line_ids.filtered(
            lambda l: l.account_id == self.cost_account)
        self.assertTrue(line.project_cost_category_id)
        self.assertEqual(line.project_cost_category_id, self.category)
        self.assertTrue(line.requires_analytic_distribution)

    def test_warn_mode_allows_but_flags(self):
        self._set_mode('warn')
        bill = self._vendor_bill([{'account': self.cost_account}])
        self.assertTrue(bill.invoice_line_ids)

    def test_off_mode_allows(self):
        self._set_mode('off')
        bill = self._vendor_bill([{'account': self.cost_account}])
        self.assertTrue(bill.invoice_line_ids)

    def test_credit_note_is_guarded(self):
        """A vendor credit note on a cost account is guarded too."""
        self._set_mode('strict')
        with self.assertRaises(ValidationError):
            self.env['account.move'].create({
                'move_type': 'in_refund',
                'partner_id': self.env['res.partner'].search([], limit=1).id,
                'invoice_date': '2026-01-15',
                'line_ids': [self._bill_line(account=self.cost_account)],
            })

    def test_manual_journal_is_guarded(self):
        self._set_mode('strict')
        with self.assertRaises(ValidationError):
            self.env['account.move'].create({
                'move_type': 'entry',
                'date': '2026-01-15',
                'line_ids': [self._bill_line(account=self.cost_account)],
            })

    # ------------------------------------------------------------------
    # 3. Costed aggregation -- the WIP filter fix
    # ------------------------------------------------------------------
    def test_capitalised_cost_is_counted(self):
        """The whole point: capitalised WIP now reaches ``Costed``."""
        project = self.env['property.project'].search(
            [('project_analytic_account_id', '=', self.analytic_project.id)], limit=1)
        if not project:
            project = self.env['property.project'].create({
                'name': 'Test Costing Project',
                'code': 'TESTCP',
                'company_id': self.company.id,
                'project_analytic_account_id': self.analytic_project.id,
            })
        self._set_mode('warn')
        bill = self._vendor_bill([{
            'account': self.cost_account,
            'distribution': {
                '%s,%s' % (self.analytic_project.id, self.analytic_category.id): 100,
            },
        }])
        bill.action_post()
        project.invalidate_recordset()
        project._compute_budget_totals()
        self.assertAlmostEqual(project.analytic_costed, 1000.0, places=2)

    # ------------------------------------------------------------------
    # 4. Project derivation
    # ------------------------------------------------------------------
    def test_project_derived_from_distribution(self):
        """The project tag follows the coding, not the discipline."""
        project = self.env['property.project'].search(
            [('project_analytic_account_id', '=', self.analytic_project.id)], limit=1)
        if not project:
            project = self.env['property.project'].create({
                'name': 'Test Derivation Project',
                'code': 'TESTDP',
                'company_id': self.company.id,
                'project_analytic_account_id': self.analytic_project.id,
            })
        self._set_mode('warn')
        bill = self._vendor_bill([{
            'account': self.cost_account,
            'distribution': {
                '%s,%s' % (self.analytic_project.id, self.analytic_category.id): 100,
            },
        }])
        self.assertEqual(bill.project_id, project)
