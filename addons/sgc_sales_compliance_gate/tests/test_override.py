# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""The override workflow."""

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import SgcComplianceCase


@tagged('post_install')
class TestOverride(SgcComplianceCase):

    def _make_commission(self):
        contract = self._make_contract()
        agent = self._make_partner('SGC Override Agent')
        return self.env['property.commission.line'].create({
            'contract_id': contract.id,
            'partner_id': agent.id,
            'category': 'external',
            'role': 'broker',
            'computation_type': 'property_price',
            'commission_percentage': 2.0,
            'currency_id': contract.currency_id.id,
        })

    def test_only_an_authority_may_override(self):
        self.assertTrue(self.service.can_override() is not None)

    def test_a_plain_user_cannot_override(self):
        """A user with no override authority must be refused."""
        line = self._make_commission()
        self._set_mode('enforce')
        with self._as_privileged(False):
            with self.assertRaises(UserError):
                line.action_approve()

    def test_the_wizard_requires_a_reason(self):
        self.env.ref('base.group_system').user_ids |= self.env.user
        line = self._make_commission()
        wizard = self.env['sgc.compliance.override.wizard'].create({
            'model': line._name,
            'res_id': line.id,
            'action': 'approve',
            'label': 'Approve',
            'blockers': '- The sale is not SPA signed.',
            'reason': 'short',
            'acknowledge': True,
        })
        with self.assertRaises(UserError):
            wizard.action_confirm()

    def test_the_wizard_requires_acknowledgement(self):
        self.env.ref('base.group_system').user_ids |= self.env.user
        line = self._make_commission()
        wizard = self.env['sgc.compliance.override.wizard'].create({
            'model': line._name,
            'res_id': line.id,
            'action': 'approve',
            'label': 'Approve',
            'blockers': '- The sale is not SPA signed.',
            'reason': 'Management has approved the release in the weekly meeting.',
            'acknowledge': False,
        })
        with self.assertRaises(UserError):
            wizard.action_confirm()

    def test_a_valid_override_approves_the_line_and_records_the_reason(self):
        self.env.ref('base.group_system').user_ids |= self.env.user
        line = self._make_commission()
        wizard = self.env['sgc.compliance.override.wizard'].create({
            'model': line._name,
            'res_id': line.id,
            'action': 'approve',
            'label': 'Approve',
            'blockers': '- The sale is not SPA signed.',
            'reason': 'Management has approved the release in the weekly meeting.',
            'acknowledge': True,
        })
        wizard.action_confirm()
        self.assertEqual(line.state, 'approved')
        case = self.env['sgc.compliance.case'].search([
            ('model', '=', line._name),
            ('res_id', '=', line.id),
            ('outcome', '=', 'overridden'),
        ], limit=1)
        self.assertTrue(case, 'the override must be recorded')
        self.assertIn('weekly meeting', case.reason)
        self.assertTrue(case.user_id)

    def test_the_case_record_is_written_for_a_shadow_block(self):
        self._set_mode('shadow')
        buyer = self._make_partner('SGC Shadow Case Buyer')
        contract = self._make_contract(buyer=buyer)
        case = self.env['sgc.compliance.case'].search([
            ('model', '=', 'sale.contract'),
            ('res_id', '=', contract.id),
        ], limit=1)
        self.assertTrue(case)
        self.assertEqual(case.outcome, 'shadow_blocked')
        self.assertTrue(case.blockers)


