# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""The partner-level compliance state."""

from odoo.tests.common import tagged

from .common import SgcComplianceCase


@tagged('post_install')
class TestComplianceState(SgcComplianceCase):

    def test_kyc_state_follows_the_application(self):
        buyer = self._make_partner('SGC No KYC')
        self.assertEqual(self.service.party_kyc_state(buyer), 'missing')

        application = self._make_kyc(buyer, state='draft')
        self.assertEqual(self.service.party_kyc_state(buyer), 'draft')

        application.state = 'approved'
        self.assertEqual(self.service.party_kyc_state(buyer), 'approved')

    def test_screening_state(self):
        buyer = self._make_partner('SGC Unscreened')
        self.assertEqual(self.service.party_screening_state(buyer), 'not_screened')

        self._make_screening(buyer, state='pending')
        self.assertEqual(self.service.party_screening_state(buyer), 'pending')

        self._make_screening(buyer, state='cleared')
        self.assertEqual(self.service.party_screening_state(buyer), 'cleared')

    def test_a_confirmed_match_wins_over_a_cleared_result(self):
        buyer = self._make_partner('SGC Matched')
        self._make_screening(buyer, state='cleared')
        self._make_screening(buyer, state='match')
        self.assertEqual(self.service.party_screening_state(buyer), 'match')

    def test_risk_state(self):
        buyer = self._make_partner('SGC Unassessed')
        self.assertEqual(self.service.party_risk_state(buyer), 'not_assessed')
        self._make_risk(buyer, state='reviewed')
        self.assertEqual(self.service.party_risk_state(buyer), 'reviewed')
        self._make_risk(buyer, state='approved')
        self.assertEqual(self.service.party_risk_state(buyer), 'approved')

    def test_blockers_are_reported(self):
        buyer = self._make_partner('SGC Blocked')
        blockers = self.service.party_blockers(buyer)
        self.assertTrue(blockers)
        self.assertFalse(self.service.party_is_clear(buyer))
        # Every blocker must say what is wrong, not just that something is.
        self.assertTrue(any('KYC' in b for b in blockers))

    def test_a_fully_cleared_party_has_no_blockers(self):
        buyer = self._make_clear_buyer()
        self.assertEqual(self.service.party_blockers(buyer), [])
        self.assertTrue(self.service.party_is_clear(buyer))
        self.assertTrue(self.service.party_is_registered_customer(buyer))

    def test_partner_computed_fields(self):
        buyer = self._make_clear_buyer()
        self.assertTrue(buyer.sgc_compliance_clear)
        self.assertEqual(buyer.sgc_kyc_state, 'approved')
        self.assertEqual(buyer.sgc_screening_state, 'cleared')
        self.assertEqual(buyer.sgc_risk_state, 'approved')

    def test_an_unapproved_kyc_means_not_a_customer(self):
        buyer = self._make_partner('SGC Not Registered')
        self._make_kyc(buyer, state='submitted')
        buyer.customer_rank = 1
        self.assertFalse(self.service.party_is_registered_customer(buyer))

