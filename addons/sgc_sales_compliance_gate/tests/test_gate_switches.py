# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""The per-gate switches, including the softened KYC acceptance."""

from odoo import fields
from odoo.tests.common import tagged
from dateutil.relativedelta import relativedelta

from .common import SgcComplianceCase


@tagged('post_install')
class TestGateSwitches(SgcComplianceCase):

    def test_gates_default_to_on(self):
        """A gate with no parameter set behaves as its default says.

        The parameter is removed rather than set to ``1``, because the absent
        parameter is the case the default covers: a tenant that has never
        touched a gate must get the strict behaviour.
        """
        params = self.env['ir.config_parameter'].sudo()
        for name in self.service.GATE_DEFAULTS:
            params.set_param(self.service.PARAM_GATE_PREFIX + name, False)
        self.env.registry.clear_cache('stable')
        for name in self.service.GATE_DEFAULTS:
            self.assertTrue(self.service._gate(name), '%s should default to on' % name)

    def test_a_switch_takes_effect_immediately(self):
        """A switch changed now must be read back now.

        ``ir.config_parameter._get_param`` is an ormcache on the stable tier,
        so a plain ``set_param`` leaves the old value cached and the gate
        would keep using it until the next registry reload. This test fails
        if the cache is not cleared on write.
        """
        key = self.service.PARAM_GATE_PREFIX + 'gate_kyc_screening'
        self.service._set_gate('gate_kyc_screening', False)
        self.assertFalse(self.service._gate('gate_kyc_screening'))
        self.assertEqual(
            self.env['ir.config_parameter'].sudo().get_param(key), '0')
        self.service._set_gate('gate_kyc_screening', True)
        self.assertTrue(self.service._gate('gate_kyc_screening'))
        self.assertEqual(
            self.env['ir.config_parameter'].sudo().get_param(key), '1')

    def test_the_enforcement_mode_takes_effect_immediately(self):
        self.service._set_mode('shadow')
        try:
            self.assertEqual(self.service._mode(), 'shadow')
        finally:
            self.service._set_mode('off')
        self.assertEqual(self.service._mode(), 'off')

    def test_a_broker_is_registered_even_though_the_agent_status_defaults_to_unregistered(self):
        """The two registration fields both default to a non-empty value.

        Reading them in order would find the agent status first and report
        every broker as unregistered, which would block every broker's
        commission.
        """
        broker = self._make_partner('SGC Broker Only')
        self.assertEqual(broker.sgc_agent_status, 'unregistered')
        self.assertFalse(broker.sgc_broker_status)
        self.assertEqual(self.service.party_registration_state(broker), 'unregistered')

        broker.sgc_broker_status = 'registered'
        self.assertEqual(self.service.party_registration_state(broker), 'registered')

        # an agent registered through the agent field also works
        agent = self._make_partner('SGC Agent Only')
        agent.sgc_agent_status = 'registered'
        self.assertEqual(self.service.party_registration_state(agent), 'registered')

    def test_an_expired_registration_is_reported_as_expired(self):
        broker = self._make_partner('SGC Expired Broker')
        broker.sgc_broker_status = 'registered'
        broker.sgc_agreement_expiry = fields.Date.today() - relativedelta(days=1)
        self.assertEqual(self.service.party_registration_state(broker), 'expired')

    def test_a_gate_can_be_switched_off_and_on(self):
        self.assertTrue(self.service._gate('gate_kyc_accepted'))
        self.service._set_gate('gate_kyc_accepted', False)
        self.assertFalse(self.service._gate('gate_kyc_accepted'))
        self.service._set_gate('gate_kyc_accepted', True)
        self.assertTrue(self.service._gate('gate_kyc_accepted'))

    def test_submitted_kyc_is_enough_only_when_the_gate_is_off(self):
        partner = self._make_partner('SGC Submitted Only')
        self._make_kyc(partner, state='submitted')

        # strict: not sufficient
        self.assertFalse(self.service.kyc_is_sufficient(partner))

        # softened: a submitted application is accepted
        self.service._set_gate('gate_kyc_accepted', False)
        try:
            self.assertTrue(self.service.kyc_is_sufficient(partner))
            # a submitted KYC no longer blocks, but the softening stays visible
            blockers = self.service.party_blockers(partner)
            self.assertFalse(
                any('KYC' in b and 'not approved' in b for b in blockers),
                'the softened KYC must no longer block')
            notes = self.service.party_notes(partner)
            self.assertTrue(any('softened' in n for n in notes))
            # and the other rules still apply
            self.assertTrue(any('screening' in b.lower() for b in blockers),
                            'the screening rule must still apply')
        finally:
            self.service._set_gate('gate_kyc_accepted', True)

    def test_a_draft_kyc_is_never_enough(self):
        partner = self._make_partner('SGC Draft Only')
        self._make_kyc(partner, state='draft')
        self.service._set_gate('gate_kyc_accepted', False)
        try:
            self.assertFalse(self.service.kyc_is_sufficient(partner))
        finally:
            self.service._set_gate('gate_kyc_accepted', True)

    def test_softening_kyc_does_not_soften_the_sanctions_match(self):
        partner = self._make_partner('SGC Matched Party')
        self._make_kyc(partner, state='submitted')
        self._make_screening(partner, state='match')
        self.service._set_gate('gate_kyc_accepted', False)
        try:
            blockers = self.service.party_blockers(partner)
            self.assertTrue(any('match' in b.lower() for b in blockers),
                            'a confirmed match must always block')
        finally:
            self.service._set_gate('gate_kyc_accepted', True)

    def test_the_spa_gate_can_be_switched_off(self):
        self._set_mode('enforce')
        buyer = self._make_partner('SGC Unclear Buyer')
        contract = self._make_contract(buyer=buyer)

        self.service._set_gate('gate_spa_kyc', False)
        try:
            self.assertTrue(self.service.check_spa_issuance(contract)['ok'])
            contract.write({'state': 'spa_issued'})
            self.assertEqual(contract.state, 'spa_issued')
        finally:
            self.service._set_gate('gate_spa_kyc', True)

    def test_the_collection_rule_can_be_switched_off(self):
        line = self._make_commission_helper()
        self.service._set_gate('gate_commission_collection', False)
        try:
            result = self.service.check_commission(line)
            self.assertFalse(
                any('proven collected' in b for b in result['blockers']),
                'the collection rule should no longer be reported',
            )
        finally:
            self.service._set_gate('gate_commission_collection', True)

    def test_the_vat_rule_can_be_switched_off(self):
        contract = self._make_contract()
        # a VAT-registered company, so the rule has something to say
        company_agent = self._make_partner('SGC VAT Co', is_company=True, vat='100123456789003')
        line = self.env['property.commission.line'].create({
            'contract_id': contract.id,
            'partner_id': company_agent.id,
            'category': 'external',
            'role': 'broker',
            'computation_type': 'property_price',
            'commission_percentage': 2.0,
            'currency_id': contract.currency_id.id,
        })
        # registered company with no tax attached -> must be reported
        self.assertEqual(
            self.service.party_vat_registration(company_agent), 'registered')
        self.assertFalse(self.service.check_commission_vat(line)['ok'])
        self.service._set_gate('gate_commission_vat', False)
        try:
            self.assertTrue(self.service.check_commission_vat(line)['ok'])
        finally:
            self.service._set_gate('gate_commission_vat', True)

    def test_stored_states_are_refreshed_when_a_switch_changes(self):
        """A stored computed field cannot depend on a system parameter.

        Without an explicit refresh, flipping a switch would leave every
        partner and contract showing the answer from before the change.
        """
        buyer = self._make_partner('SGC Stale State Buyer')
        self._make_kyc(buyer, state='submitted')
        # everything except the KYC is in order, so the KYC rule is the only
        # thing that can change the answer
        self._make_screening(buyer, state='cleared')
        self._make_risk(buyer, state='approved')
        buyer.customer_rank = 1
        self.service.refresh_compliance_states()
        # with the KYC gate on, a submitted application is not enough
        self.assertFalse(buyer.sgc_compliance_clear)

        self.service._set_gate('gate_kyc_accepted', False)
        try:
            self.service.refresh_compliance_states()
            buyer.invalidate_recordset()
            self.assertTrue(
                buyer.sgc_compliance_clear,
                'the stored state must follow the switch')
        finally:
            self.service._set_gate('gate_kyc_accepted', True)
            self.service.refresh_compliance_states()

    def test_the_settings_screen_round_trips(self):
        settings = self.env['sgc.compliance.settings'].create({
            'enforcement_mode': 'shadow',
            'gate_kyc_accepted': False,
            'gate_commission_vat': False,
        })
        settings.action_apply()
        try:
            self.assertEqual(self.service._mode(), 'shadow')
            self.assertFalse(self.service._gate('gate_kyc_accepted'))
            self.assertFalse(self.service._gate('gate_commission_vat'))
            self.assertTrue(self.service._gate('gate_kyc_screening'))
        finally:
            self.service._set_mode('off')
            for name in self.service.GATE_DEFAULTS:
                self.service._set_gate(name, True)

    # ------------------------------------------------------------------
    def _make_commission_helper(self):
        contract = self._make_contract()
        agent = self._make_partner('SGC Collection Agent')
        return self.env['property.commission.line'].create({
            'contract_id': contract.id,
            'partner_id': agent.id,
            'category': 'external',
            'role': 'broker',
            'computation_type': 'property_price',
            'commission_percentage': 2.0,
            'currency_id': contract.currency_id.id,
        })