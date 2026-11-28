# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""R1 and R2 - the contract creation gate and the SPA issuance gate."""

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import SgcComplianceCase


@tagged('post_install')
class TestContractGate(SgcComplianceCase):

    def test_a_buyer_without_kyc_blocks_the_contract(self):
        self._set_mode('enforce')
        buyer = self._make_partner('SGC No KYC Buyer')
        with self._as_privileged(False):
            with self.assertRaises(UserError):
                self._make_contract(buyer=buyer)

    def test_a_buyer_with_kyc_lets_the_contract_through(self):
        self._set_mode('enforce')
        buyer = self._make_clear_buyer()
        contract = self._make_contract(buyer=buyer)
        self.assertTrue(contract.exists())
        self.assertTrue(contract.sgc_compliance_clear)

    def test_shadow_mode_records_but_does_not_block(self):
        self._set_mode('shadow')
        buyer = self._make_partner('SGC Shadow Buyer')
        contract = self._make_contract(buyer=buyer)
        self.assertTrue(contract.exists())
        case = self.env['sgc.compliance.case'].search([
            ('model', '=', 'sale.contract'),
            ('res_id', '=', contract.id),
            ('outcome', '=', 'shadow_blocked'),
        ], limit=1)
        self.assertTrue(case, 'the shadow block should have been recorded')
        self.assertIn('KYC', case.blockers)

    def test_off_mode_does_not_evaluate_anything(self):
        self._set_mode('off')
        buyer = self._make_partner('SGC Off Buyer')
        contract = self._make_contract(buyer=buyer)
        self.assertTrue(contract.exists())
        self.assertFalse(
            self.env['sgc.compliance.case'].search_count([
                ('model', '=', 'sale.contract'),
                ('res_id', '=', contract.id),
            ]),
        )

    def test_grandfathered_contracts_are_exempt(self):
        # The contract is imported while the gate is off, then the gate comes on.
        self._set_mode('off')
        buyer = self._make_partner('SGC Legacy Buyer')
        contract = self._make_contract(buyer=buyer)
        self._set_mode('enforce')
        contract.action_sgc_grandfather()
        self.assertTrue(contract.sgc_compliance_grandfathered)
        # A grandfathered contract may move into an SPA state.
        contract.write({'state': 'spa_issued'})
        self.assertEqual(contract.state, 'spa_issued')

    def test_spa_issuance_is_blocked_without_screening(self):
        self._set_mode('off')
        buyer = self._make_partner('SGC SPA Buyer')
        self._make_kyc(buyer, state='approved')
        buyer.customer_rank = 1
        contract = self._make_contract(buyer=buyer)
        self._set_mode('enforce')
        with self._as_privileged(False):
            with self.assertRaises(UserError):
                contract.write({'state': 'spa_issued'})

    def test_spa_issuance_is_allowed_once_everything_is_processed(self):
        self._set_mode('enforce')
        buyer = self._make_clear_buyer()
        contract = self._make_contract(buyer=buyer)
        contract.write({'state': 'spa_issued'})
        self.assertEqual(contract.state, 'spa_issued')

    def test_the_spa_gate_covers_the_joint_buyer(self):
        self._set_mode('enforce')
        buyer = self._make_clear_buyer()
        contract = self._make_contract(buyer=buyer)
        # Name a joint buyer that has not been through KYC.
        joint = self._make_partner('SGC Joint Buyer')
        if 'joint_buyer_id' in contract._fields:
            contract.joint_buyer_id = joint.id
            with self._as_privileged(False):
                with self.assertRaises(UserError):
                    contract.write({'state': 'spa_issued'})
        else:
            # The spine does not carry a joint buyer yet: the gate must at
            # least not crash.
            contract.write({'state': 'spa_issued'})
            self.assertEqual(contract.state, 'spa_issued')

