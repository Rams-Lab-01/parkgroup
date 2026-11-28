# -*- coding: utf-8 -*-
from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestHrAppraisal(TransactionCase):
    """Behavioral tests for sgc_appraisal: record defaults, cascade
    deletion, and the employee/manager row-level security rules defined
    in security/hr_appraisal_security.xml.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.group_employee = cls.env.ref('sgc_appraisal.oh_appraisal_group_employee')
        cls.group_manager = cls.env.ref('sgc_appraisal.oh_appraisal_group_manager')

        cls.user_alice = cls.env['res.users'].create({
            'name': 'Alice Employee',
            'login': 'alice_appraisal_test',
            'email': 'alice.appraisal.test@example.com',
            'group_ids': [(6, 0, [cls.group_employee.id])],
        })
        cls.user_bob = cls.env['res.users'].create({
            'name': 'Bob Employee',
            'login': 'bob_appraisal_test',
            'email': 'bob.appraisal.test@example.com',
            'group_ids': [(6, 0, [cls.group_employee.id])],
        })
        cls.user_carol_manager = cls.env['res.users'].create({
            'name': 'Carol Manager',
            'login': 'carol_appraisal_test',
            'email': 'carol.appraisal.test@example.com',
            'group_ids': [(6, 0, [cls.group_manager.id])],
        })

        cls.employee_alice = cls.env['hr.employee'].create({
            'name': 'Alice Employee',
            'user_id': cls.user_alice.id,
        })
        cls.employee_carol = cls.env['hr.employee'].create({
            'name': 'Carol Manager',
            'user_id': cls.user_carol_manager.id,
        })

    def _make_appraisal(self, as_user, manager_employee=None):
        return self.env['hr.appraisal'].with_user(as_user).create({
            'name': 'Q1 Appraisal',
            'employee_id': self.employee_alice.id,
            'manager_id': (manager_employee or self.employee_carol).id,
            'date_from': '2026-01-01',
            'date_to': '2026-03-31',
        })

    def test_defaults(self):
        appraisal = self._make_appraisal(self.user_alice)
        self.assertEqual(appraisal.state, 'draft')
        self.assertEqual(appraisal.creater_id, self.user_alice)
        self.assertEqual(appraisal.company_id, self.env.company)

    def test_goal_cascade_delete(self):
        appraisal = self._make_appraisal(self.user_alice)
        goal = self.env['hr.appraisal.goal'].create({
            'appraisal_id': appraisal.id,
            'name': 'Ship the release',
        })
        self.assertEqual(goal.state, 'draft')
        appraisal.sudo().unlink()
        self.assertFalse(goal.exists())

    def test_employee_rule_sees_only_own_appraisal(self):
        """hr_appraisal_rule_employee scopes visibility to creater_id = user."""
        alice_appraisal = self._make_appraisal(self.user_alice)
        bob_appraisal = self._make_appraisal(self.user_bob)

        visible_to_alice = self.env['hr.appraisal'].with_user(self.user_alice).search(
            [('id', 'in', [alice_appraisal.id, bob_appraisal.id])]
        )
        self.assertEqual(visible_to_alice, alice_appraisal)
        self.assertNotIn(bob_appraisal, visible_to_alice)

    def test_manager_rule_sees_reports_and_own(self):
        """hr_appraisal_rule_manager: visible if the acting user is the named
        manager OR the creator — not appraisals belonging to unrelated staff.
        """
        alice_appraisal = self._make_appraisal(self.user_alice, manager_employee=self.employee_carol)
        bob_appraisal = self._make_appraisal(self.user_bob, manager_employee=self.employee_alice)

        visible_to_carol = self.env['hr.appraisal'].with_user(self.user_carol_manager).search(
            [('id', 'in', [alice_appraisal.id, bob_appraisal.id])]
        )
        self.assertIn(alice_appraisal, visible_to_carol)
        self.assertNotIn(bob_appraisal, visible_to_carol)

    def test_employee_cannot_write_others_appraisal(self):
        bob_appraisal = self._make_appraisal(self.user_bob)
        with self.assertRaises(AccessError):
            bob_appraisal.with_user(self.user_alice).write({'state': 'submit'})
