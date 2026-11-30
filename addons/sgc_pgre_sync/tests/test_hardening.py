# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""13 Nov 2026 hardening: customer invoices are not polled, source
cancellations are followed when nothing is applied locally, a dry run leaves
the cursor alone, parked records come back, partner names match across
spelling variants."""

from odoo import fields

from odoo.addons.sgc_pgre_sync.services import poller, reconciler, specs

from .common import (
    FakeClient,
    PgreSyncCommon,
    SRC_INCOME_ID,
    SRC_MOVE_ID,
    SRC_MOVE_LINE_ID,
    SRC_MOVE_LINE_2_ID,
    SRC_PAYMENT_ID,
    SRC_PAYMENT_NAME,
    source_move,
    source_move_line,
    source_payment,
)

MOVE = 'account.move'
PAYMENT = 'account.payment'


class TestHardening(PgreSyncCommon):
    def _mirror_move(self):
        return self.env[MOVE].search([('ref', 'like', 'INV-5001')])

    def _mirror_payment(self):
        return self.env[PAYMENT].search([('memo', '=', '[PHI] Rcpt 5001')])

    def _posted_mirror(self):
        rows = [dict(source_move_line(SRC_MOVE_LINE_ID), account_id=[SRC_INCOME_ID, 'Income'],
                     credit=1000.0),
                dict(source_move_line(SRC_MOVE_LINE_2_ID, quantity=0.0, price_unit=0.0),
                     display_type='payment_term', debit=1000.0)]
        applier = self._applier(FakeClient(move_lines=rows))
        applier.apply_records(MOVE, [source_move(
            state='posted', line_ids=(SRC_MOVE_LINE_ID, SRC_MOVE_LINE_2_ID))])
        move = self._mirror_move()
        self.assertEqual(move.state, 'posted')
        return applier, move


    # ---- customer invoices are Odoo's own
    def test_poll_never_fetches_customer_invoices(self):
        seen = []

        class Capture(FakeClient):
            def search_read(self, model, domain, fields, order=None, batch=500, context=None):
                seen.append((model, list(domain)))
                return []

        poller._poll_model(self.env, Capture(), MOVE, True)
        self.assertTrue(seen)
        from odoo.fields import Domain
        Move = self.env[MOVE]
        fee = Move.new({'move_type': 'out_invoice', 'ref': 'OC/2026/0001 - Admin Fee'})
        inst = Move.new({'move_type': 'out_invoice', 'ref': 'OC/2026/0001 - Installment 7'})
        bill = Move.new({'move_type': 'in_invoice', 'ref': 'Installment of a loan'})
        credit = Move.new({'move_type': 'out_refund', 'ref': 'Admin Fee'})
        for model, domain in seen:
            keep = (fee + inst + bill + credit).filtered_domain(Domain(specs.poll_domain(MOVE)))
            self.assertEqual(keep, fee + bill)
            for leaf in specs.poll_domain(MOVE):
                self.assertIn(leaf, domain)
        # the nightly sweep must still see them, or every bound one looks deleted
        self.assertEqual(specs.source_domain(MOVE), [])

    def test_parked_record_is_retried_after_six_hours(self):
        log = self.env['pgre.sync.log']
        log.log(model=MOVE, pgre_id=910003, vps_id=0, action='conflict', dry_run=False,
                summary='Parked account.move #910003: journal missing')
        log.log(model=MOVE, pgre_id=910004, vps_id=0, action='conflict', dry_run=False,
                summary='Parked account.move #910004: journal missing')
        self.env.flush_all()
        self.env.cr.execute("UPDATE pgre_sync_log SET create_date = now() - interval '7 hours' "
                            "WHERE pgre_id = 910003")
        retry = poller._failed_ids(self.env, MOVE)
        self.assertIn(910003, retry)
        self.assertNotIn(910004, retry)

    # ---- cancellations
    def test_source_cancel_cancels_unpaid_posted_invoice(self):
        applier, move = self._posted_mirror()
        applier.apply_records(MOVE, [source_move(state='cancel', write_date='2026-10-07 11:00:00')])
        self.assertEqual(move.state, 'cancel')
        self.assertEqual(self.env['pgre.sync.binding'].get_binding(MOVE, SRC_MOVE_ID).state, 'synced')

    def test_source_cancel_leaves_paid_invoice_for_review(self):
        applier, move = self._posted_mirror()
        receivable = move.line_ids.filtered('debit')
        counter = self.env[MOVE].create({
            'date': '2026-10-07', 'journal_id': self.misc_journal.id,
            'line_ids': [
                (0, 0, {'account_id': receivable.account_id.id, 'partner_id': move.partner_id.id,
                        'credit': 10.0, 'name': 'part payment'}),
                (0, 0, {'account_id': self.income.id, 'debit': 10.0, 'name': 'part payment'}),
            ]})
        counter.action_post()
        if not (receivable.matched_debit_ids or receivable.matched_credit_ids):
            (receivable + counter.line_ids.filtered('credit')).reconcile()
        self.assertTrue(applier.is_applied(move))
        applier.apply_records(MOVE, [source_move(state='cancel', write_date='2026-10-07 11:00:00')])
        self.assertEqual(move.state, 'posted')
        self.assertEqual(
            self.env['pgre.sync.binding'].get_binding(MOVE, SRC_MOVE_ID).state, 'needs_review')

    def test_dry_run_cancel_changes_nothing(self):
        _applier, move = self._posted_mirror()
        self._applier(FakeClient(), dry_run=True).apply_records(
            MOVE, [source_move(state='cancel', write_date='2026-10-07 11:00:00')])
        self.assertEqual(move.state, 'posted')

    def test_source_cancel_cancels_unapplied_posted_payment(self):
        applier = self._applier(FakeClient())
        applier.apply_records(PAYMENT, [source_payment(state='posted')])
        payment = self._mirror_payment()
        self.assertIn(payment.state, ('in_process', 'paid'))
        applier.apply_records(
            PAYMENT, [source_payment(state='cancel', write_date='2026-10-07 11:00:00')])
        self.assertEqual(payment.state, 'canceled')
        self.assertEqual(
            self.env['pgre.sync.binding'].get_binding(PAYMENT, SRC_PAYMENT_ID).state, 'synced')

    def test_cancelled_source_payment_is_never_created(self):
        for state in ('cancel', 'canceled'):
            self._applier(FakeClient()).apply_records(PAYMENT, [source_payment(state=state)])
        self.assertFalse(self._mirror_payment())

    # ---- poller and verifier
    def test_dry_run_poll_leaves_the_cursor(self):
        cursor = self.env['pgre.sync.cursor'].get_cursor(PAYMENT)
        before = cursor.last_write_date
        fake = FakeClient(payments=[source_payment(write_date='2031-01-01 00:00:00')])
        poller._poll_model(self.env, fake, PAYMENT, True)
        self.assertEqual(cursor.last_write_date, before)
        poller._poll_model(self.env, fake, PAYMENT, False)
        self.assertEqual(fields.Datetime.to_string(cursor.last_write_date), '2031-01-01 00:00:00')

    def test_verifier_reports_a_local_cancel(self):
        applier = self._applier(FakeClient())
        applier.apply_records(PAYMENT, [source_payment(state='posted')])
        fake = FakeClient(payments=[source_payment(state='posted')])
        self.assertEqual(reconciler.verify_bound(
            self.env, fake, PAYMENT, 'amount', ('posted', 'in_process', 'paid')), 0)
        payment = self._mirror_payment()
        payment.action_draft()
        payment.action_cancel()
        self.assertEqual(reconciler.verify_bound(
            self.env, fake, PAYMENT, 'amount', ('posted', 'in_process', 'paid')), 1)

    # ---- partner names
    def test_partner_spelling_variant_reuses_the_contact(self):
        local = self.env['res.partner'].create({'name': 'Gj Properties Investments L.L.C'})
        applier = self._applier(FakeClient())
        found = applier.resolve_partner([919001, 'GJ Properties Investments LLC'])
        self.assertEqual(found, local)

    def test_partner_variant_with_two_candidates_is_parked(self):
        from odoo.addons.sgc_pgre_sync.services.applier_base import DependencyMissing
        self.env['res.partner'].create([{'name': 'Etihad Water & Electricity'},
                                        {'name': 'Etihad Water And Electricity.'}])
        with self.assertRaises(DependencyMissing):
            self._applier(FakeClient()).resolve_partner([919002, 'Etihad Water And Electricity'])

    def test_record_on_the_hold_list_is_parked_not_applied(self):
        self.env['ir.config_parameter'].sudo().set_param(
            'pgre_sync.hold.%s' % PAYMENT, '12, %s' % SRC_PAYMENT_ID)
        counts = poller._poll_model(self.env, FakeClient(payments=[source_payment()]), PAYMENT, False)
        self.assertEqual(counts['created'], 0)
        self.assertFalse(self._mirror_payment())
        self.env.cr.execute("UPDATE pgre_sync_log SET create_date = now() - interval '7 hours' "
                            "WHERE pgre_id = %s", [SRC_PAYMENT_ID])
        self.assertIn(SRC_PAYMENT_ID, poller._failed_ids(self.env, PAYMENT))

    # ---- 30 Nov: one number means one record in both systems
    def test_posted_payment_takes_the_pgre_number(self):
        self._applier(FakeClient()).apply_records(PAYMENT, [source_payment(state='posted')])
        payment = self._mirror_payment()
        self.assertEqual((payment.name, payment.move_id.name), (SRC_PAYMENT_NAME, SRC_PAYMENT_NAME))

    def test_pgre_number_used_locally_keeps_the_odoo_number(self):
        holder = self._book_migrated_entry(SRC_PAYMENT_NAME, amount=1.0, journal=self.bank_journal)
        self._applier(FakeClient()).apply_records(PAYMENT, [source_payment(state='posted')])
        payment = self._mirror_payment()
        self.assertTrue(payment)
        self.assertNotEqual(payment.move_id.name, SRC_PAYMENT_NAME)
        self.assertEqual(holder.name, SRC_PAYMENT_NAME)
        self.assertTrue(self.env['pgre.sync.log'].search_count([
            ('pgre_id', '=', SRC_PAYMENT_ID), ('action', '=', 'conflict'),
            ('summary', 'like', 'already used by local move %s' % holder.id)]))
