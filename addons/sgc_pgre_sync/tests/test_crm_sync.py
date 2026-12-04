# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""CRM opportunity -> sale contract -> inventory mirror.

Runs on a dedicated empty database (the shared fixture skips itself when the
production binding table is present).
"""

from odoo import fields

from .common import FakeClient, PgreSyncCommon

LEAD_MODEL = 'crm.lead'
UNIT_MODEL = 'product.template'

LEAD_ID = 9100
ARCHIVED_DUPLICATE_ID = 9099
TEMPLATE_ID = 9101
LEAD_PARTNER_ID = 9001  # bound to cls.buyer by the shared fixture
UNIT_NUMBER = '901'
UNIT_NAME = 'Park Residency - Studio 901'


def source_lead(lead_id=LEAD_ID, active=True, write_date='2026-10-07 08:00:00'):
    return {
        'id': lead_id,
        'name': UNIT_NUMBER,
        'type': 'opportunity',
        'stage_id': [8, 'SPA'],
        'partner_id': [LEAD_PARTNER_ID, 'Test Buyer'],
        'partner_name': 'Test Buyer',
        'email_from': 'buyer@example.com',
        'phone': '+971500000000',
        'property_id': [TEMPLATE_ID, '[%s] %s' % (UNIT_NUMBER, UNIT_NUMBER)],
        'expected_revenue': 100000.0,
        'probability': 0.06,
        'company_id': [1, 'PARK HOMES INTERNATIONAL REAL ESTATE LLC'],
        'active': active,
        'create_date': '2026-08-26 07:40:39',
        'date_last_stage_update': '2026-08-26 09:16:16',
        'write_date': write_date,
    }


def source_template(write_date='2026-08-26 09:16:16'):
    return {
        'id': TEMPLATE_ID,
        'name': UNIT_NUMBER,
        'default_code': UNIT_NUMBER,
        'building_name': 'Park Residency',
        'company_id': [1, 'PARK HOMES INTERNATIONAL REAL ESTATE PLC'],
        'state': 'reserved',
        'sale_ok': True,
        'net_price': 100000.0,
        'bedrooms': 1,
        'property_area': 700.0,
        'floor': 9,
        'write_date': write_date,
    }


class TestCrmContractSync(PgreSyncCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['property.project'].create({
            'name': 'Park Residency',
            'company_id': cls.company.id,
        })
        cls.unit = cls.env['property.details'].create({
            'name': UNIT_NAME,
            'project_id': cls.project.id,
            'unit_number': UNIT_NUMBER,
            'company_id': cls.company.id,
            'state': 'available',
        })

    def _applier_with_unit(self, dry_run=False):
        fake = FakeClient(templates={TEMPLATE_ID: source_template()})
        return self._applier(fake, dry_run=dry_run)

    def test_spa_opportunity_creates_contract_and_sells_unit(self):
        applier = self._applier_with_unit()
        counts = applier.apply_records(LEAD_MODEL, [source_lead()])
        self.assertEqual(counts['created'], 1)

        lead = self.env['crm.lead'].search([('name', '=', UNIT_NUMBER)])
        self.assertEqual(len(lead), 1)
        self.assertEqual(lead.property_id, self.unit)
        self.assertEqual(lead.stage_id.name, 'Won')

        contract = self.env['sale.contract'].search([('property_id', '=', self.unit.id)])
        self.assertEqual(len(contract), 1)
        self.assertEqual(contract.buyer_id, self.buyer)
        if 'lead_id' in contract._fields:
            self.assertEqual(contract.lead_id, lead)
        self.assertEqual(contract.state, 'spa_signed')
        self.assertAlmostEqual(contract.sale_price, 100000.0)
        self.assertEqual(contract.contract_date, fields.Date.to_date('2026-08-26'))
        self.assertEqual(self.unit.state, 'sold')

        self.assertTrue(self.env['pgre.sync.binding'].get_binding(LEAD_MODEL, LEAD_ID))
        self.assertTrue(self.env['pgre.sync.binding'].get_binding('sale.contract', LEAD_ID))

    def test_second_poll_skips_and_does_not_duplicate(self):
        applier = self._applier_with_unit()
        applier.apply_records(LEAD_MODEL, [source_lead()])
        counts = applier.apply_records(LEAD_MODEL, [source_lead()])
        self.assertEqual(counts['skipped'], 1)
        self.assertEqual(self.env['sale.contract'].search_count(
            [('property_id', '=', self.unit.id)]), 1)

    def test_archived_duplicate_cannot_claim_the_live_lead(self):
        """An archived copy with the same customer/unit must be skipped after
        the live opportunity has bound the local lead and its contract."""
        applier = self._applier_with_unit()
        applier.apply_records(LEAD_MODEL, [source_lead()])
        counts = applier.apply_records(
            LEAD_MODEL, [source_lead(ARCHIVED_DUPLICATE_ID, active=False)])
        self.assertEqual(counts['skipped'], 1)
        self.assertEqual(self.env['sale.contract'].search_count(
            [('property_id', '=', self.unit.id)]), 1)
        self.assertEqual(self.env['crm.lead'].search_count([('name', '=', UNIT_NUMBER)]), 1)

    def test_unit_state_respects_a_signed_local_contract(self):
        """A stale remote 'free' must not release a unit whose local contract is
        signed: the local contract wins over the remote flag."""
        applier = self._applier_with_unit()
        applier.apply_records(LEAD_MODEL, [source_lead()])
        stale = source_template()
        stale['state'] = 'free'
        counts = applier.apply_records(UNIT_MODEL, [stale])
        # blank unit details may be filled from PGRE; the state must stay sold
        self.assertEqual(counts['errors'] + counts['parked'], 0)
        self.assertEqual(self.unit.state, 'sold')
