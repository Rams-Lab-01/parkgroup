# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
import base64
from datetime import date, timedelta

from odoo import fields
from odoo.exceptions import UserError, AccessError
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestOffplanRegistration(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.Property = cls.env['property.details']
        cls.Project = cls.env['property.project']
        cls.Contract = cls.env['sale.contract']
        cls.Rule = cls.env['offplan.registration.rule']
        cls.ShareLog = cls.env['offplan.registration.share.log']

        cls.state_du = cls.env['res.country.state'].search(
            [('code', '=', 'DU'), ('country_id.code', '=', 'AE')], limit=1)
        cls.state_az = cls.env['res.country.state'].search(
            [('code', '=', 'AZ'), ('country_id.code', '=', 'AE')], limit=1)
        cls.state_rk = cls.env['res.country.state'].search(
            [('code', '=', 'RK'), ('country_id.code', '=', 'AE')], limit=1)

        group_user = cls.env.ref('base.group_user')
        group_officer = cls.env.ref(
            'sgc_offplan_rental_property_management.property_rental_officer')
        group_manager = cls.env.ref(
            'sgc_offplan_rental_property_management.property_rental_manager')
        from odoo.addons.sgc_offplan_rental_property_management.services import (
            sgc_audit_internal_service)
        service = sgc_audit_internal_service.SgcAuditInternalService(cls.env)
        service.guard_begin('res.users', None)
        try:
            cls.officer_user = cls.env['res.users'].create({
                'name': 'Offplan Officer', 'login': 'offplan_officer_test',
                'group_ids': [(6, 0, [group_user.id, group_officer.id])],
            })
            cls.manager_user = cls.env['res.users'].create({
                'name': 'Offplan Manager', 'login': 'offplan_manager_test',
                'group_ids': [(6, 0, [group_user.id, group_manager.id])],
            })
        finally:
            service.guard_end('res.users', None)

        cls.buyer = cls.env['res.partner'].create({
            'name': 'Offplan Buyer', 'email': 'offplan.buyer@example.com'})
        cls.joint_buyer = cls.env['res.partner'].create({
            'name': 'Joint Buyer', 'email': 'joint.buyer@example.com'})

        cls.project = cls.Project.create({'name': 'OPR Test Project', 'city': 'Dubai'})
        cls.unit = cls.Property.create({
            'name': 'OPR-Unit-1', 'project_id': cls.project.id, 'city': 'Dubai',
            'listing_category': 'offplan_sale', 'sale_price': 1000000.0,
        })

    # ------------------------------------------------------------------
    def _make_contract(self, unit=None, **vals):
        unit = unit or self.unit
        base = {
            'property_id': unit.id,
            'buyer_id': self.buyer.id,
            'sale_price': unit.sale_price or 1000000.0,
            'contract_date': date(2026, 1, 1),
        }
        base.update(vals)
        return self.Contract.create(base)

    def _make_unit(self, **vals):
        data = {'name': 'Unit X', 'project_id': self.project.id, 'sale_price': 500000.0}
        data.update(vals)
        return self.Property.create(data)

    # ------------------------------------------------------------------
    # Resolution / rules
    # ------------------------------------------------------------------
    def test_rule_seed(self):
        dubai = self.Rule.search([('emirate_id', '=', self.state_du.id)], limit=1)
        self.assertTrue(dubai, 'The Dubai rule seed must exist')
        self.assertEqual(dubai.local_reg_name, 'Oqood')
        self.assertEqual(dubai.deadline_days, 90)
        self.assertEqual(dubai.fee_percentage, 4.0)
        self.assertTrue(dubai.rule_verified)
        abu = self.Rule.search([('emirate_id', '=', self.state_az.id)], limit=1)
        self.assertEqual(abu.local_reg_name, 'DARI')
        self.assertFalse(abu.rule_verified)

    def test_resolution_from_unit(self):
        contract = self._make_contract()
        self.assertTrue(contract.offplan_reg_is_offplan)
        self.assertEqual(contract.offplan_reg_emirate_id, self.state_du)
        self.assertEqual(contract.offplan_reg_rule_id.local_reg_name, 'Oqood')
        self.assertTrue(contract.offplan_reg_required)
        self.assertEqual(contract.offplan_reg_status, 'pending')
        self.assertEqual(contract.offplan_reg_base_source, 'contract_date')
        self.assertEqual(
            contract.offplan_reg_deadline,
            contract.offplan_reg_base_date + timedelta(days=90))
        self.assertEqual(
            contract.offplan_reg_overdue,
            contract.offplan_reg_deadline < fields.Date.context_today(contract))
        self.assertEqual(contract.offplan_reg_fee_amount, 40000.0)  # 4%

    def test_city_mapping(self):
        unit = self._make_unit(city='Ras Al Khaimah', listing_category='offplan_sale')
        contract = self._make_contract(unit)
        self.assertEqual(contract.offplan_reg_emirate_id, self.state_rk)

    def test_state_beats_city(self):
        unit = self._make_unit(city='Dubai', state_id=self.state_az.id,
                               listing_category='offplan_sale')
        contract = self._make_contract(unit)
        self.assertEqual(contract.offplan_reg_emirate_id, self.state_az)

    def test_needs_review_when_unresolved(self):
        unit = self._make_unit(city=False, state_id=False)  # no category, no city
        contract = self._make_contract(unit)
        self.assertFalse(contract.offplan_reg_is_offplan)
        self.assertTrue(contract.offplan_reg_needs_review)
        self.assertFalse(contract.offplan_reg_required)
        self.assertEqual(contract.offplan_reg_status, 'not_required')

    def test_spa_signed_date_preferred(self):
        contract = self._make_contract()
        contract.spa_signed_date = date(2026, 2, 1)
        self.assertEqual(contract.offplan_reg_base_source, 'spa_signed')
        self.assertEqual(contract.offplan_reg_deadline, date(2026, 5, 2))  # +90
        contract.spa_signed_date = False
        self.assertEqual(contract.offplan_reg_base_source, 'contract_date')
        self.assertEqual(contract.offplan_reg_deadline, date(2026, 4, 1))

    def test_unverified_rule_no_deadline(self):
        unit = self._make_unit(city='Abu Dhabi', listing_category='offplan_sale')
        contract = self._make_contract(unit)
        self.assertEqual(contract.offplan_reg_rule_id.local_reg_name, 'DARI')
        self.assertFalse(contract.offplan_reg_deadline_configured)
        self.assertFalse(contract.offplan_reg_deadline)
        activities = contract.activity_ids.filtered(
            lambda a: a.summary and a.summary.startswith('[OffPlanReg] Deadline not configured'))
        self.assertTrue(activities, 'A manager activity must be created for an unverified rule')

    # ------------------------------------------------------------------
    # Workflow
    # ------------------------------------------------------------------
    def test_no_skip_transitions(self):
        contract = self._make_contract()
        with self.assertRaises(UserError):
            contract.action_offplan_reg_issue()          # cannot issue before submit
        contract.action_offplan_reg_submit()
        self.assertEqual(contract.offplan_reg_status, 'submitted')
        with self.assertRaises(UserError):
            contract.action_offplan_reg_convert()        # cannot convert before issue
        with self.assertRaises(UserError):
            contract.action_offplan_reg_issue()          # missing certificate pieces

    def test_issue_requires_certificate(self):
        contract = self._make_contract()
        contract.action_offplan_reg_submit()
        contract.write({
            'offplan_reg_certificate_no': 'OQ-123',
            'offplan_reg_issue_date': date(2026, 3, 1),
            'offplan_reg_certificate': base64.b64encode(b'%PDF-1.4 test'),
            'offplan_reg_certificate_filename': 'oqood.pdf',
        })
        contract.action_offplan_reg_issue()
        self.assertEqual(contract.offplan_reg_status, 'issued')

    def test_convert_requires_title_deed(self):
        contract = self._make_contract()
        contract.action_offplan_reg_submit()
        contract.write({
            'offplan_reg_certificate_no': 'OQ-1',
            'offplan_reg_issue_date': date(2026, 3, 1),
            'offplan_reg_certificate': base64.b64encode(b'%PDF-1.4 test'),
            'offplan_reg_certificate_filename': 'oqood.pdf',
        })
        contract.action_offplan_reg_issue()
        with self.assertRaises(UserError):
            contract.action_offplan_reg_convert()        # no title deed number
        contract.property_id.title_deed_number = 'TD-999'
        contract.action_offplan_reg_convert()
        self.assertEqual(contract.offplan_reg_status, 'converted')

    def test_reject_requires_reason(self):
        contract = self._make_contract()
        with self.assertRaises(UserError):
            contract.action_offplan_reg_reject()
        contract.offplan_reg_rejection_reason = 'Missing NOC'
        contract.action_offplan_reg_reject()
        self.assertEqual(contract.offplan_reg_status, 'rejected')

    def test_cancel_requires_reason(self):
        contract = self._make_contract()
        with self.assertRaises(UserError):
            contract.action_offplan_reg_cancel()
        contract.offplan_reg_cancel_reason = 'Buyer withdrew'
        contract.action_offplan_reg_cancel()
        self.assertEqual(contract.offplan_reg_status, 'cancelled')

    def test_reset_manager_only(self):
        contract = self._make_contract()
        contract.offplan_reg_cancel_reason = 'x'
        contract.action_offplan_reg_cancel()
        with self.assertRaises(AccessError):
            contract.with_user(self.officer_user).action_offplan_reg_reset()
        contract.with_user(self.manager_user).action_offplan_reg_reset()
        self.assertEqual(contract.offplan_reg_status, 'pending')

    def test_contract_cancel_cancels_registration(self):
        contract = self._make_contract()
        contract.action_offplan_reg_submit()
        contract.state = 'cancelled'
        self.assertEqual(contract.offplan_reg_status, 'cancelled')
        self.assertTrue(contract.offplan_reg_cancel_reason)

    # ------------------------------------------------------------------
    # Sharing
    # ------------------------------------------------------------------
    def _issued_contract(self):
        contract = self._make_contract()
        contract.action_offplan_reg_submit()
        contract.write({
            'offplan_reg_certificate_no': 'OQ-777',
            'offplan_reg_issue_date': date(2026, 3, 1),
            'offplan_reg_certificate': base64.b64encode(b'%PDF-1.4 test'),
            'offplan_reg_certificate_filename': 'oqood.pdf',
            'joint_buyer_id': self.joint_buyer.id,
        })
        contract.action_offplan_reg_issue()
        return contract

    def test_share_creates_log_and_portal(self):
        contract = self._issued_contract()
        contract.action_offplan_reg_share()
        self.assertTrue(contract.offplan_reg_portal_visible)
        self.assertTrue(contract.offplan_reg_shared)
        self.assertEqual(contract.offplan_reg_share_count, 1)
        log = contract.offplan_reg_share_log_ids
        self.assertEqual(log.status, 'shared')
        self.assertIn(self.buyer.email, log.recipient)
        self.assertIn(self.joint_buyer.email, log.recipient)

    def test_share_requires_issued(self):
        contract = self._make_contract()  # pending
        with self.assertRaises(UserError):
            contract.action_offplan_reg_share()

    # ------------------------------------------------------------------
    # Cron
    # ------------------------------------------------------------------
    def test_cron_reminder_and_overdue(self):
        due_soon = self._make_contract(contract_date=date.today() - timedelta(days=60))
        self.assertEqual(due_soon.offplan_reg_days_left, 30)
        self.Contract._cron_offplan_registration()
        due_soon.invalidate_recordset()
        self.assertTrue(due_soon.activity_ids.filtered(
            lambda a: a.summary and a.summary.startswith('[OffPlanReg] Reminder')))

        overdue = self._make_contract(contract_date=date.today() - timedelta(days=100))
        self.assertTrue(overdue.offplan_reg_overdue)
        self.Contract._cron_offplan_registration()
        overdue.invalidate_recordset()
        self.assertTrue(overdue.activity_ids.filtered(
            lambda a: a.summary and a.summary.startswith('[OffPlanReg] Overdue')))
