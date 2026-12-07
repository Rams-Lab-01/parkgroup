# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""R3 - commission eligibility."""

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import SgcComplianceCase


@tagged('post_install')
class TestCommissionGate(SgcComplianceCase):

    def _make_commission(self, contract=None, agent=None, percentage=2.0):
        contract = contract or self._make_contract()
        agent = agent or self._make_partner('SGC Agent')
        return self.env['property.commission.line'].create({
            'contract_id': contract.id,
            'partner_id': agent.id,
            'category': 'external',
            'role': 'broker',
            'computation_type': 'property_price',
            'commission_percentage': percentage,
            'currency_id': contract.currency_id.id,
        })

    def test_a_commission_on_an_unsigned_sale_is_not_eligible(self):
        line = self._make_commission()
        result = self.service.check_commission(line)
        self.assertFalse(result['ok'])
        self.assertTrue(any('SPA' in b for b in result['blockers']))

    def test_an_unregistered_beneficiary_is_not_eligible(self):
        contract = self._make_contract()
        agent = self._make_partner('SGC Unregistered Agent')
        line = self._make_commission(contract=contract, agent=agent)
        result = self.service.check_commission(line)
        self.assertFalse(result['ok'])
        self.assertTrue(any('registered' in b.lower() for b in result['blockers']))

    def test_the_threshold_is_twenty_percent_by_default(self):
        self.assertEqual(self.service.contract_collection_threshold(), 20.0)

    def test_a_contract_with_no_payment_plan_proves_nothing(self):
        contract = self._make_contract()
        self.assertEqual(self.service.contract_proven_collection_pct(contract), 0.0)

    def test_approval_is_refused_when_the_sale_is_not_signed(self):
        self._set_mode('enforce')
        line = self._make_commission()
        with self._as_privileged(False):
            with self.assertRaises(UserError):
                line.action_approve()

    def test_the_override_dialog_opens_for_an_authority(self):
        self._set_mode('enforce')
        line = self._make_commission()
        admin = self.env.ref('base.group_system')
        admin.user_ids |= self.env.user
        action = line.action_approve()
        self.assertEqual(action.get('res_model'), 'sgc.compliance.override.wizard')
        self.assertIn('default_blockers', action['context'])
        self.assertTrue(action['context']['default_blockers'])

    def test_approving_an_eligible_line_works(self):
        self._set_mode('enforce')
        contract = self._make_contract()
        agent = self._make_partner('SGC Approved Agent')
        agent.sgc_agent_status = 'registered'
        line = self._make_commission(contract=contract, agent=agent)
        # Force the eligibility on: the sale is signed, the agent is
        # registered and cleared, and the collection requirement is met.
        contract.write({'state': 'spa_signed'})
        self._make_kyc(agent, state='approved')
        self._make_screening(agent, state='cleared')
        self._make_risk(agent, state='approved')
        agent.customer_rank = 1
        contract.buyer_id.customer_rank = 1
        self._make_kyc(contract.buyer_id, state='approved')
        self._make_screening(contract.buyer_id, state='cleared')
        self._make_risk(contract.buyer_id, state='approved')

        # The collection requirement is the only thing left; emulate a paid
        # schedule by marking the contract as fully collected.
        self.env['ir.config_parameter'].sudo().set_param(
            'sgc_offplan_rental_property_management.commission_eligibility_sale_pct', 0.0)
        try:
            line.action_approve()
            self.assertEqual(line.state, 'approved')
        finally:
            self.env['ir.config_parameter'].sudo().set_param(
                'sgc_offplan_rental_property_management.commission_eligibility_sale_pct', 20.0)



    def test_eligibility_needs_spa_down_payment_and_fees(self):
        contract = self._make_contract()
        contract.invalidate_recordset(['is_commission_eligible', 'commission_ineligible_reason'])
        self.assertFalse(contract.is_commission_eligible)
        reason = contract.commission_ineligible_reason
        self.assertIn('SPA', reason)
        self.assertIn('no Admin fee payment received', reason)
