# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""R4 - the contract-driven auto-fill."""

from odoo.tests.common import tagged

from .common import SgcComplianceCase


@tagged('post_install')
class TestAutofill(SgcComplianceCase):

    def _make_payment(self, unit=None):
        partner = self._make_partner('SGC Payer')
        return self.env['account.payment'].create({
            'partner_id': partner.id,
            'amount': 1000.0,
            'payment_type': 'inbound',
            'company_id': self.Company.id,
            'journal_id': self.journal.id,
            'manual_property_id': (unit or self.unit).id,
        })

    def test_the_resolver_finds_the_contract_for_a_unit(self):
        contract = self._make_contract()
        resolver = self.env['sgc.contract.resolver']
        self.assertEqual(resolver.resolve_for_unit(self.unit), contract)
        self.assertFalse(resolver.resolve_for_unit(self.joint_unit))

    def test_the_resolver_prefers_the_most_advanced_contract(self):
        draft = self._make_contract()
        signed = self._make_contract(state='spa_signed')
        resolver = self.env['sgc.contract.resolver']
        self.assertEqual(resolver.resolve_for_unit(self.unit), signed)

    def test_loading_from_the_contract_fills_the_buyer(self):
        buyer = self._make_clear_buyer('SGC Auto Fill Buyer')
        buyer.write({
            'x_passport_number': 'P1234567',
            'x_emirates_id': '784-1990-1234567-1',
        })
        contract = self._make_contract(buyer=buyer)
        payment = self._make_payment()
        payment.action_load_from_contract()
        self.assertEqual(payment.sgc_sale_contract_id, contract)
        self.assertEqual(payment.sgc_buyer_name, buyer.name)
        self.assertEqual(payment.sgc_buyer_passport_no, 'P1234567')
        self.assertEqual(payment.sgc_buyer_emirates_id, '784-1990-1234567-1')
        self.assertEqual(payment.sgc_contract_reference, contract.name)
        self.assertEqual(payment.sgc_sale_price, contract.sale_price)

    def test_the_joint_buyer_is_pulled_when_the_spine_carries_one(self):
        buyer = self._make_clear_buyer('SGC Main Buyer')
        joint = self._make_clear_buyer('SGC Second Buyer')
        contract = self._make_contract(buyer=buyer)
        if 'joint_buyer_id' not in contract._fields:
            self.skipTest('this spine does not carry a joint buyer')
        contract.joint_buyer_id = joint.id
        payment = self._make_payment()
        payment.action_load_from_contract()
        self.assertEqual(payment.sgc_joint_buyer_id, joint)
        self.assertEqual(payment.sgc_joint_buyer_name, joint.name)

    def test_the_sale_price_is_pulled(self):
        contract = self._make_contract(sale_price=123456.0)
        payment = self._make_payment()
        payment.action_load_from_contract()
        self.assertEqual(payment.sgc_sale_price, 123456.0)

    def test_the_fields_stay_overridable(self):
        """A finance user must be able to correct what the contract does not carry."""
        buyer = self._make_clear_buyer('SGC Override Buyer')
        self._make_contract(buyer=buyer)
        payment = self._make_payment()
        payment.action_load_from_contract()
        payment.write({'sgc_buyer_name': 'Corrected Name'})
        self.assertEqual(payment.sgc_buyer_name, 'Corrected Name')

        # An onchange only *suggests*: it must not wipe a manual correction.
        payment.manual_property_id = self.unit.id
        payment._onchange_manual_property_id_sgc_contract()
        self.assertEqual(payment.sgc_buyer_name, 'Corrected Name')

        # The explicit button is a clean refresh, so it does overwrite.
        payment.action_load_from_contract()
        self.assertEqual(payment.sgc_buyer_name, buyer.name)

