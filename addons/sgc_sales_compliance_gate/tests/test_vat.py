# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""R5 - the VAT rule."""

from odoo.tests.common import tagged

from .common import SgcComplianceCase


@tagged('post_install')
class TestVatRule(SgcComplianceCase):

    def test_an_individual_is_outside_the_scope_of_vat(self):
        agent = self._make_partner('SGC Freelance Agent', is_company=False)
        self.assertEqual(self.service.party_vat_registration(agent), 'not_applicable')
        self.assertEqual(self.service.party_vat_rate(agent), 0.0)

    def test_a_company_with_a_valid_trn_is_registered(self):
        company = self._make_partner('SGC Registered Co', is_company=True, vat='100123456789003')
        self.assertEqual(self.service.party_vat_registration(company), 'registered')
        self.assertEqual(self.service.party_vat_rate(company), 5.0)

    def test_a_company_without_a_trn_is_not_registered(self):
        company = self._make_partner('SGC Unregistered Co', is_company=True)
        self.assertEqual(self.service.party_vat_registration(company), 'unregistered_company')
        self.assertEqual(self.service.party_vat_rate(company), 0.0)

    def test_a_malformed_trn_is_flagged(self):
        company = self._make_partner('SGC Bad TRN Co', is_company=True, vat='12345')
        self.assertEqual(self.service.party_vat_registration(company), 'invalid_trn')

    def test_the_trn_structure(self):
        self.assertTrue(self.service._valid_trn('100123456789003'))
        self.assertTrue(self.service._valid_trn('300123456789003'))
        self.assertFalse(self.service._valid_trn('200123456789003'))
        self.assertFalse(self.service._valid_trn('10012345678900'))
        self.assertFalse(self.service._valid_trn('10012345678900X'))
        self.assertFalse(self.service._valid_trn(''))
        self.assertFalse(self.service._valid_trn(None))

    def test_an_individual_must_not_carry_vat(self):
        contract = self._make_contract()
        agent = self._make_partner('SGC Agent No VAT', is_company=False)
        line = self.env['property.commission.line'].create({
            'contract_id': contract.id,
            'partner_id': agent.id,
            'category': 'external',
            'role': 'broker',
            'computation_type': 'property_price',
            'commission_percentage': 2.0,
            'currency_id': contract.currency_id.id,
        })
        tax = self._make_tax()
        line.write({'tax_ids': [(6, 0, tax.ids)]})
        result = self.service.check_commission_vat(line)
        self.assertFalse(result['ok'])
        self.assertTrue(any('individual' in b for b in result['blockers']))

        # Applying the correct tax removes it.
        line.action_apply_vat()
        self.assertFalse(line.tax_ids)
        self.assertTrue(self.service.check_commission_vat(line)['ok'])

    def test_a_registered_company_must_carry_the_tax(self):
        contract = self._make_contract()
        company = self._make_partner('SGC VAT Co', is_company=True, vat='100123456789003')
        line = self.env['property.commission.line'].create({
            'contract_id': contract.id,
            'partner_id': company.id,
            'category': 'external',
            'role': 'broker',
            'computation_type': 'property_price',
            'commission_percentage': 2.0,
            'currency_id': contract.currency_id.id,
        })
        result = self.service.check_commission_vat(line)
        self.assertFalse(result['ok'], 'a registered company with no tax must be reported')

        # The tax the rule expects is the company's own 5% purchase tax.
        tax = self.service._vat_tax_for_company(contract.company_id)
        self.assertTrue(tax, 'the company must have a 5% purchase tax configured')
        line.write({'tax_ids': [(6, 0, tax.ids)]})
        self.assertTrue(self.service.check_commission_vat(line)['ok'])
        self.assertFalse(line.sgc_tax_mismatch)

    def test_an_invalid_trn_blocks_the_bill(self):
        contract = self._make_contract()
        company = self._make_partner('SGC Invalid TRN Co', is_company=True, vat='999')
        line = self.env['property.commission.line'].create({
            'contract_id': contract.id,
            'partner_id': company.id,
            'category': 'external',
            'role': 'broker',
            'computation_type': 'property_price',
            'commission_percentage': 2.0,
            'currency_id': contract.currency_id.id,
        })
        result = self.service.check_commission_vat(line)
        self.assertFalse(result['ok'])
        self.assertTrue(any('TRN' in b for b in result['blockers']))


