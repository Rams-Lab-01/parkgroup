"""The PGRE sync must never replace a unit that was linked by hand.

Runs only where sgc_pgre_sync is installed; it reuses that module's own test fixtures.
"""
import logging
from unittest.mock import patch

from odoo.tests import tagged

try:
    from odoo.addons.sgc_pgre_sync.services import specs
    from odoo.addons.sgc_pgre_sync.services.units import backfill_units
    from odoo.addons.sgc_pgre_sync.tests.common import (
        FakeClient, PgreSyncCommon, SRC_MOVE_ID, SRC_PAYMENT_ID, source_move, source_move_line, source_payment)
except ImportError:  # sync module not installed: nothing to protect
    PgreSyncCommon = None

if PgreSyncCommon:
    from odoo.addons.sgc_pgre_sync.services.applier_base import PgreApplierBase

    MOVE, PAYMENT = 'account.move', 'account.payment'
    TEMPLATES = {n: {'id': n, 'name': 'U%s' % n, 'default_code': 'U%s' % n, 'building_name': 'ULS Building'}
                 for n in (901, 902)}

    @tagged('post_install', '-at_install')
    class TestSyncKeepsManualLink(PgreSyncCommon):

        @classmethod
        def setUpClass(cls):
            super().setUpClass()
            cls.project = cls.env['property.project'].create({'name': 'ULS Project'})
            cls.legacy_unit, cls.moved_unit, cls.manual_unit = (cls.env['property.details'].create(
                {'name': 'ULS %s' % n, 'unit_number': n, 'project_id': cls.project.id}) for n in ('U901', 'U902', 'M1'))
            building_patch = patch.dict(specs.BUILDING_PROJECTS, {'ULSBUILDING': 'ULS Project'})
            building_patch.start()
            cls.addClassCleanup(building_patch.stop)
            # On a production clone the source company name resolves to a real
            # res.company whose journals are NOT the test journals, so the
            # journal/company guard parks every record. Pin the applier to the
            # test company for the duration of the suite.
            company_patch = patch.object(
                PgreApplierBase, 'resolve_company', lambda self, value: cls.env.company)
            company_patch.start()
            cls.addClassCleanup(company_patch.stop)

        def _payment(self, template=901, write_date='2026-10-07 09:00:00', **extra):
            rec = source_payment(state='posted', write_date=write_date)
            rec['property_id'] = [template, 'unit'] if template else False
            # The staging DB is a production clone: the canned legacy names
            # ('P-001', F-001...) collide with real migrated entries shipped
            # there, and find_migrated_twin would swallow the sync. Unique
            # names keep the duplicate guard silent in the test.
            rec['name'] = 'ULS-RCPT-9001'
            rec.update(extra)
            return rec

        def _mirror(self, model, src_id):
            return self.env[model].browse(self.env['pgre.sync.binding'].get_binding(model, src_id).vps_id)

        def _link(self, record, unit):
            self.env['unit.link.wizard'].with_context(
                active_model=record._name, active_ids=record.ids).create({
                    'project_id': unit.project_id.id,   # locked first in the new pair flow
                    'property_id': unit.id}).action_link()

        def test_payment_update_from_legacy_keeps_manual_unit(self):
            applier = self._applier(FakeClient(templates=TEMPLATES))
            counts = applier.apply_records(PAYMENT, [self._payment()])
            self.assertEqual(counts['errors'], 0, counts)
            payment = self._mirror(PAYMENT, SRC_PAYMENT_ID)
            self.assertEqual(payment.property_id, self.legacy_unit)
            self._link(payment, self.manual_unit)
            # legacy moves the payment to another unit and edits it
            counts = applier.apply_records(
                PAYMENT, [self._payment(template=902, write_date='2026-10-07 11:00:00', memo='Rcpt changed')])
            self.assertEqual(counts['errors'], 0)
            self.assertEqual(payment.property_id, self.manual_unit)
            self.assertEqual(payment.manual_property_id, self.manual_unit)
            self.assertEqual(payment.project_id, self.project)
            self.assertEqual(payment.pgre_property_id, self.moved_unit)   # legacy unit stays visible
            self.assertTrue(payment.pgre_unit_differs)
            self.assertIn('Rcpt changed', payment.memo)                   # the rest of the sync still works

        def test_invoice_update_from_legacy_keeps_manual_unit(self):
            rec = source_move()
            rec['name'] = 'ULS-INV-9002'   # unique: real clones carry 'P-001' style names
            rec['property_id'] = [901, 'unit']
            applier = self._applier(FakeClient(move_lines=[source_move_line()], templates=TEMPLATES))
            counts = applier.apply_records(MOVE, [rec])
            self.assertEqual(counts['errors'], 0, counts)
            move = self._mirror(MOVE, SRC_MOVE_ID)
            self.assertEqual(move.property_id, self.legacy_unit)
            self._link(move, self.manual_unit)
            newer = dict(rec, property_id=[902, 'unit'], write_date='2026-10-07 11:00:00')
            counts = applier.apply_records(MOVE, [newer])
            self.assertEqual(counts['errors'], 0)
            self.assertEqual(move.property_id, self.manual_unit)
            self.assertEqual(move.pgre_property_id, self.moved_unit)
            self.assertTrue(move.pgre_unit_differs)

        def test_unit_backfill_keeps_manual_unit(self):
            counts = self._applier(FakeClient()).apply_records(PAYMENT, [self._payment(template=False)])
            self.assertEqual(counts['errors'], 0, counts)
            payment = self._mirror(PAYMENT, SRC_PAYMENT_ID)
            self._link(payment, self.manual_unit)
            remote = FakeClient(payments=[{'id': SRC_PAYMENT_ID, 'property_id': [901, 'unit']}], templates=TEMPLATES)
            done = backfill_units(self.env, remote, dry_run=False)
            self.assertEqual(done['models'][PAYMENT]['filled'], 0)
            self.assertEqual(done['models'][PAYMENT]['differs'], 1)
            self.assertEqual(payment.property_id, self.manual_unit)
            self.assertEqual(payment.pgre_property_id, self.legacy_unit)

        def test_sync_fills_the_unit_again_once_the_link_is_removed_from_a_blank_record(self):
            """By design the sync fills a blank unit: removing the only source of a unit lets the legacy one in."""
            counts = self._applier(FakeClient()).apply_records(PAYMENT, [self._payment(template=False)])
            self.assertEqual(counts['errors'], 0, counts)
            payment = self._mirror(PAYMENT, SRC_PAYMENT_ID)
            self._link(payment, self.manual_unit)
            self.env['unit.link.wizard'].with_context(
                active_model=PAYMENT, active_ids=payment.ids).create({}).action_unlink()
            self.assertFalse(payment.property_id)
            remote = FakeClient(payments=[{'id': SRC_PAYMENT_ID, 'property_id': [901, 'unit']}], templates=TEMPLATES)
            backfill_units(self.env, remote, dry_run=False)
            self.assertEqual(payment.property_id, self.legacy_unit)
