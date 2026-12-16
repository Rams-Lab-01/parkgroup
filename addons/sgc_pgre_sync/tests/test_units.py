# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Unit and project come from the legacy unit (a product.template); the sync only fills blanks."""

from unittest.mock import patch

from odoo.addons.sgc_pgre_sync.services import specs
from odoo.addons.sgc_pgre_sync.services.units import backfill_units

from .common import (
    FakeClient,
    PgreSyncCommon,
    SRC_MOVE_ID,
    SRC_PAYMENT_ID,
    source_move,
    source_move_line,
    source_payment,
)

MOVE = 'account.move'
PAYMENT = 'account.payment'
TEMPLATES = {
    901: {'id': 901, 'name': 'T101', 'default_code': 'T101', 'building_name': 'PGRE Test Building'},
    902: {'id': 902, 'name': '7', 'default_code': '7', 'building_name': 'Ajman Test Tower'},
    903: {'id': 903, 'name': 'T102', 'default_code': 'T102', 'building_name': False,
          'company_id': [3, 'Test Company']},
}


class TestLegacyUnit(PgreSyncCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['property.project'].create({'name': 'PGRE Test Project'})
        cls.unit = cls.env['property.details'].create(
            {'name': 'PGRE T101', 'unit_number': 'T101', 'project_id': cls.project.id})
        cls.other_unit = cls.env['property.details'].create(
            {'name': 'PGRE T102', 'unit_number': 'T102', 'project_id': cls.project.id})
        for target, extra in ((specs.BUILDING_PROJECTS, {'PGRETESTBUILDING': 'PGRE Test Project'}),
                              (specs.COMPANY_PROJECTS, {3: 'PGRE Test Project'})):
            patcher = patch.dict(target, extra)
            patcher.start()
            cls.addClassCleanup(patcher.stop)

    def _payment(self, template=901, write_date='2026-10-07 09:00:00'):
        rec = source_payment(state='posted', write_date=write_date)
        rec['property_id'] = [template, 'unit'] if template else False
        return rec

    def _mirror_payment(self):
        binding = self.env['pgre.sync.binding'].get_binding(PAYMENT, SRC_PAYMENT_ID)
        return self.env[PAYMENT].browse(binding.vps_id)

    def test_new_payment_carries_unit_and_project(self):
        applier = self._applier(FakeClient(templates=TEMPLATES))
        applier.apply_records(PAYMENT, [self._payment()])
        payment = self._mirror_payment()
        self.assertEqual(payment.property_id, self.unit)
        self.assertEqual(payment.project_id, self.project)
        self.assertEqual(payment.property_unit_no, 'T101')
        self.assertEqual(payment.pgre_property_id, self.unit)
        self.assertFalse(payment.pgre_unit_differs)

    def test_unit_without_building_falls_back_to_its_company(self):
        applier = self._applier(FakeClient(templates=TEMPLATES))
        applier.apply_records(PAYMENT, [self._payment(template=903)])
        self.assertEqual(self._mirror_payment().property_id, self.other_unit)

    def test_unmapped_building_still_syncs_without_unit(self):
        applier = self._applier(FakeClient(templates=TEMPLATES))
        counts = applier.apply_records(PAYMENT, [self._payment(template=902)])
        self.assertEqual(counts['created'], 1)
        self.assertFalse(self._mirror_payment().property_id)
        self.assertTrue(self.env['pgre.sync.log'].search_count(
            [('model', '=', 'property.details'), ('pgre_id', '=', 902)]))

    def test_existing_unit_is_not_overwritten(self):
        applier = self._applier(FakeClient(templates=TEMPLATES))
        applier.apply_records(PAYMENT, [self._payment()])
        payment = self._mirror_payment()
        payment.write({'property_id': self.other_unit.id, 'project_id': self.project.id})
        applier.apply_records(PAYMENT, [self._payment(write_date='2026-10-07 10:00:00')])
        self.assertEqual(payment.property_id, self.other_unit)
        self.assertEqual(payment.pgre_property_id, self.unit)
        self.assertTrue(payment.pgre_unit_differs)

    def test_new_invoice_carries_unit_and_project(self):
        rec = source_move()
        rec['property_id'] = [901, 'unit']
        applier = self._applier(FakeClient(move_lines=[source_move_line()], templates=TEMPLATES))
        applier.apply_records(MOVE, [rec])
        binding = self.env['pgre.sync.binding'].get_binding(MOVE, SRC_MOVE_ID)
        move = self.env[MOVE].browse(binding.vps_id)
        self.assertEqual(move.property_id, self.unit)
        self.assertEqual(move.project_id, self.project)

    def test_backfill_fills_blanks_and_keeps_a_different_unit(self):
        self._applier(FakeClient()).apply_records(PAYMENT, [self._payment(template=False)])
        payment = self._mirror_payment()
        self.assertFalse(payment.property_id)
        remote = FakeClient(payments=[{'id': SRC_PAYMENT_ID, 'property_id': [901, 'unit']}],
                            templates=TEMPLATES)
        dry = backfill_units(self.env, remote, dry_run=True)
        self.assertEqual(dry['models'][PAYMENT]['filled'], 1)
        self.assertFalse(payment.property_id)
        done = backfill_units(self.env, remote, dry_run=False)
        self.assertEqual(done['models'][PAYMENT]['filled'], 1)
        self.assertEqual((payment.property_id, payment.project_id), (self.unit, self.project))
        self.assertEqual(payment.pgre_property_id, self.unit)
        payment.write({'property_id': self.other_unit.id})
        again = backfill_units(self.env, remote, dry_run=False)
        self.assertEqual(again['models'][PAYMENT]['differs'], 1)
        self.assertEqual(payment.property_id, self.other_unit)

    def test_backfill_respects_exclusion_parameter(self):
        """A unit removed by a data repair is never refilled by the backfill."""
        self._applier(FakeClient()).apply_records(PAYMENT, [self._payment(template=False)])
        payment = self._mirror_payment()
        self.assertFalse(payment.property_id)
        self.env['ir.config_parameter'].sudo().set_param(
            'pgre_sync.backfill_exclude_vps_ids', str(payment.id))
        remote = FakeClient(payments=[{'id': SRC_PAYMENT_ID, 'property_id': [901, 'unit']}],
                            templates=TEMPLATES)
        res = backfill_units(self.env, remote, dry_run=False)
        self.assertEqual(res['models'][PAYMENT]['excluded'], 1)
        self.assertEqual(res['models'][PAYMENT]['filled'], 0)
        self.assertFalse(payment.property_id)
