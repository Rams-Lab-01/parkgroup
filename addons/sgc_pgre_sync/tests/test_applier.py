# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Applier behaviour: dry-run safety, creation, idempotency, line diffing,
state transitions and the conflict guard."""

from odoo.addons.sgc_pgre_sync.services.applier_base import DependencyMissing, names_agree
from odoo.addons.sgc_pgre_sync.services.poller import run_poll

from .common import (
    FakeClient,
    PgreSyncCommon,
    RUN_TAG,
    SRC_ENTRY_LINE_CREDIT_ID,
    SRC_ENTRY_LINE_DEBIT_ID,
    SRC_ENTRY_MOVE_ID,
    SRC_ENTRY_NAME,
    SRC_INCOME_ID,
    SRC_MOVE_ID,
    SRC_MOVE_LINE_ID,
    SRC_MOVE_LINE_2_ID,
    SRC_NEW_PARTNER_ID,
    SRC_PAYMENT_ID,
    SRC_PAYMENT_NAME,
    SRC_RECEIVABLE_ID,
    source_entry_line,
    source_entry_move,
    source_move,
    source_move_line,
    source_payment,
)

MOVE = 'account.move'
PAYMENT = 'account.payment'


class TestApplierMove(PgreSyncCommon):
    def _mirror_move(self):
        return self.env['account.move'].search([('ref', '=', '[PHI] INV-5001')])

    def test_entry_move_mirrors_debit_credit_and_balances(self):
        """A journal entry carries its value in debit/credit, and Odoo re-checks
        the move's balance after every line create. The mirror must therefore be
        de-duplicated and built in a single call, and must carry the real amount
        rather than landing at 0.00."""
        lines = [
            source_entry_line(SRC_ENTRY_LINE_DEBIT_ID, SRC_RECEIVABLE_ID, debit=1000.0),
            source_entry_line(SRC_ENTRY_LINE_CREDIT_ID, SRC_INCOME_ID, credit=1000.0),
        ]
        applier = self._applier(FakeClient(moves=[source_entry_move()],
                                            move_lines=lines))
        counts = applier.apply_records(MOVE, [source_entry_move()])
        self.assertEqual(counts['created'], 1)
        mirror = self.env['account.move'].search([('ref', '=', '[PHI] MISC-5002')])
        self.assertEqual(len(mirror), 1)
        self.assertEqual(len(mirror.line_ids), 2,
                         'overlapping invoice_line_ids/line_ids must not duplicate lines')
        self.assertAlmostEqual(mirror.amount_total, 1000.0)
        self.assertAlmostEqual(sum(mirror.line_ids.mapped('debit')), 1000.0)
        self.assertAlmostEqual(sum(mirror.line_ids.mapped('credit')), 1000.0)

    def test_dry_run_creates_nothing(self):
        fake = FakeClient(moves=[source_move()], move_lines=[source_move_line()])
        applier = self._applier(fake, dry_run=True)
        counts = applier.apply_records(MOVE, [source_move()])
        self.assertEqual(counts['processed'], 1)
        self.assertFalse(self.env['account.move'].search([('ref', '=', '[PHI] INV-5001')]))
        self.assertFalse(self.env['pgre.sync.binding'].get_binding(MOVE, SRC_MOVE_ID))
        log = self.env['pgre.sync.log'].search([('model', '=', MOVE)])
        self.assertTrue(log)
        self.assertTrue(all(entry.dry_run for entry in log))

    def test_create_draft_move_with_bindings(self):
        fake = FakeClient(move_lines=[source_move_line()])
        applier = self._applier(fake)
        counts = applier.apply_records(MOVE, [source_move()])
        self.assertEqual(counts['created'], 1)
        move = self._mirror_move()
        self.assertEqual(len(move), 1)
        self.assertEqual(move.state, 'draft')
        self.assertEqual(move.ref, '[PHI] INV-5001')
        self.assertEqual(len(move.invoice_line_ids), 1)
        binding = self.env['pgre.sync.binding'].get_binding(MOVE, SRC_MOVE_ID)
        self.assertEqual(binding.vps_id, move.id)
        self.assertEqual(binding.state, 'synced')
        # the source line is bound to the mirror line
        line_binding = self.env['pgre.sync.binding'].get_binding(
            'account.move.line', SRC_MOVE_LINE_ID)
        self.assertEqual(line_binding.vps_id, move.invoice_line_ids[0].id)

    def test_create_posted_move_calls_action_post(self):
        fake = FakeClient(move_lines=[source_move_line()])
        applier = self._applier(fake)
        applier.apply_records(MOVE, [source_move(state='posted')])
        move = self._mirror_move()
        self.assertEqual(move.state, 'posted')

    def test_second_run_skips(self):
        fake = FakeClient(move_lines=[source_move_line()])
        applier = self._applier(fake)
        applier.apply_records(MOVE, [source_move()])
        before = self._mirror_move().search_count([])
        counts = applier.apply_records(MOVE, [source_move()])
        self.assertEqual(counts['skipped'], 1)
        self.assertEqual(self._mirror_move().search_count([]), before)

    def test_missing_partner_is_auto_created_minimal(self):
        fake = FakeClient(move_lines=[source_move_line()])
        move_payload = source_move()
        move_payload['partner_id'] = [SRC_NEW_PARTNER_ID, 'Fresh Buyer From PGRE %s' % RUN_TAG]
        applier = self._applier(fake)
        applier.apply_records(MOVE, [move_payload])
        partner = self.env['res.partner'].search([('name', '=', 'Fresh Buyer From PGRE %s' % RUN_TAG)])
        self.assertEqual(len(partner), 1)
        binding = self.env['pgre.sync.binding'].get_binding('res.partner', SRC_NEW_PARTNER_ID)
        self.assertEqual(binding.vps_id, partner.id)
        self.assertEqual(binding.state, 'needs_review')

    def test_upper_cased_source_partner_reuses_local_record(self):
        """pgre stores partner names upper-cased. A case-sensitive '=' never
        matches the local row, so every such partner used to be auto-created as
        a duplicate. It must resolve to the existing partner instead."""
        existing = self.env['res.partner'].create(
            {'name': 'Falcon Survey Engineering Consultants'})
        applier = self._applier(FakeClient())
        resolved = applier.resolve_partner(
            [SRC_NEW_PARTNER_ID, 'FALCON SURVEY ENGINEERING CONSULTANTS'])
        self.assertEqual(resolved.id, existing.id,
                         'upper-cased source name must resolve to the local partner')
        self.assertEqual(
            self.env['res.partner'].with_context(active_test=False).search_count(
                [('name', '=ilike', 'Falcon Survey Engineering Consultants')]), 1,
            'partner must not be duplicated on case difference alone')
        self.assertFalse(
            self.env['pgre.sync.binding'].get_binding('res.partner', SRC_NEW_PARTNER_ID).exists(),
            'a name match must not be recorded as a fresh auto-created partner')

    def test_unresolvable_journal_parks_record(self):
        fake = FakeClient(move_lines=[source_move_line()])
        move_payload = source_move()
        move_payload['journal_id'] = [777777, 'No Such Journal']
        applier = self._applier(fake)
        counts = applier.apply_records(MOVE, [move_payload])
        self.assertEqual(counts['parked'], 1)
        self.assertFalse(self.env['account.move'].search([('ref', '=', '[PHI] INV-5001')]))
        # queued for retry: the poller's cursor has already moved past it
        queued = self.env['pgre.sync.binding'].get_binding(MOVE, SRC_MOVE_ID)
        self.assertEqual((queued.vps_id, queued.state), (0, 'needs_review'))
        self.assertIn('No Such Journal', queued.last_error)

    def test_retry_pass_heals_a_parked_record(self):
        """A record parked on a missing journal is lost once the cursor moves on,
        unless the poller retries the queue: with the journal created, it syncs."""
        payload = dict(source_move(state='posted'), journal_id=[777778, 'PGRESync Later Sales'])
        fake = FakeClient(moves=[payload], move_lines=[source_move_line()])
        self._applier(fake).apply_records(MOVE, [payload])
        queued = self.env['pgre.sync.binding'].get_binding(MOVE, SRC_MOVE_ID)
        self.assertTrue(queued.last_error)
        later = self.env['account.journal'].create({
            'name': 'PGRESync Later Sales', 'code': 'SYNLS', 'type': 'sale',
            'company_id': self.company.id})
        self.env.cr.execute("UPDATE pgre_sync_binding SET write_date = now() - interval '25 hours' "
                            "WHERE id = %s", [queued.id])
        queued.invalidate_recordset()
        fake.search_read = lambda *args, **kwargs: []  # nothing new upstream
        result = run_poll(self.env, remote=fake)
        self.assertEqual(result['models'][MOVE].get('retried'), 1)
        self.assertEqual(result['models'][MOVE]['created'], 1)
        move = self._mirror_move()
        self.assertEqual((move.journal_id, move.state), (later, 'posted'))
        binding = self.env['pgre.sync.binding'].get_binding(MOVE, SRC_MOVE_ID)
        self.assertEqual((binding.vps_id, binding.state, binding.last_error),
                         (move.id, 'synced', False))

    def test_names_agree_allows_spelling_but_not_another_number(self):
        self.assertTrue(names_agree('Cash Deccas - PBR1', 'Cash Decca PBR 1'))
        self.assertTrue(names_agree('PGI Mashreq Bank (USD)', 'PGI Mashreq'))
        self.assertTrue(names_agree('Customer Invoices', 'Sales'))
        self.assertFalse(names_agree('RAK Bank Escrow - PBR1', 'RAK Bank Escrow - PBR2'))
        self.assertFalse(names_agree('Commission Payable', 'Internal Commission Payable'))

    def test_journal_binding_that_disagrees_by_name_is_not_trusted(self):
        """The 8 Oct seed bound journals by code; a binding to a journal of
        another name must yield to the journal that carries the source's name."""
        escrow = self.env['account.journal'].create({
            'name': 'RAK Bank Escrow - PBR2', 'code': 'SYNBE', 'type': 'bank',
            'company_id': self.company.id})
        self.env['pgre.sync.binding'].bind('account.journal', 888003, self.bank_journal.id, False)
        applier = self._applier(FakeClient())
        self.assertEqual(applier.resolve_journal([888003, 'RAK Bank Escrow - PBR2'],
                                                 company=self.company), escrow)
        self.assertTrue(self.env['pgre.sync.log'].search_count([
            ('action', '=', 'conflict'), ('pgre_id', '=', 888003)]))

    def test_unmapped_company_parks_instead_of_defaulting(self):
        """Was: an unknown entity defaulted to the current company, booking its
        money into another entity's books."""
        payload = dict(source_move(), company_id=[99, 'NO SUCH ENTITY LLC'])
        counts = self._applier(FakeClient(move_lines=[source_move_line()])).apply_records(
            MOVE, [payload])
        self.assertEqual((counts['parked'], counts['created']), (1, 0))

    def test_company_spelled_differently_resolves_by_name(self):
        """pgre spells 'PARK I N V PROPERTIES LLC' for the local 'PARK INV ...'."""
        applier = self._applier(FakeClient())
        self.assertEqual(applier.resolve_company(
            [7, 'Park  Homes International Real-Estate LLC']), self.company)

    def test_invoice_already_billed_by_the_contract_is_parked(self):
        """Odoo's instalment generator bills the contract schedule itself; the
        pgre invoice for the same instalment would bill the customer twice."""
        project = self.env['property.project'].create({'name': 'PGRE Billing Project'})
        unit = self.env['property.details'].create(
            {'name': 'PGRE B1', 'unit_number': 'B1', 'project_id': project.id})
        contract = self.env['sale.contract'].create(
            {'name': 'SC/TEST/%s' % RUN_TAG, 'property_id': unit.id, 'buyer_id': self.buyer.id,
             'sale_price': 100000.0})
        invoice = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': self.buyer.id, 'journal_id': self.journal.id,
            'invoice_date': '2026-10-02', 'invoice_origin': contract.name,
            'invoice_line_ids': [(0, 0, {'name': 'Instalment 1', 'quantity': 1,
                                         'price_unit': 1000.0, 'account_id': self.income.id,
                                         'tax_ids': [(6, 0, [])]})],
        })
        invoice.action_post()
        self.env['sale.contract.installment'].create(
            {'contract_id': contract.id, 'name': 'Instalment 1', 'amount': 1000.0,
             'invoice_id': invoice.id})
        counts = self._applier(FakeClient(move_lines=[source_move_line()])).apply_records(
            MOVE, [source_move(state='posted')])
        self.assertEqual((counts['parked'], counts['created']), (1, 0))
        self.assertFalse(self._mirror_move())
        self.assertIn(invoice.name, self.env['pgre.sync.binding'].get_binding(
            MOVE, SRC_MOVE_ID).last_error)

    def test_journal_resolves_by_name_never_by_code(self):
        """pgre BNK8 is 'RAK Bank Escrow - PBR1' while the local BNK8 is another
        bank; resolving by code booked escrow receipts in 'PGI Mashreq Bank'."""
        Journal = self.env['account.journal']
        Journal.create({'name': 'PGI Mashreq Bank', 'code': 'SYNB8', 'type': 'bank',
                        'company_id': self.company.id})
        escrow = Journal.create({'name': 'Rak Bank Escrow - PBR1', 'code': 'SYNBA',
                                 'type': 'bank', 'company_id': self.company.id})
        applier = self._applier(FakeClient())
        self.assertEqual(applier.resolve_journal([888001, 'RAK Bank Escrow - PBR1'],
                                                 company=self.company), escrow)
        with self.assertRaises(DependencyMissing):
            applier.resolve_journal([888002, 'SYNB8'], company=self.company)

    def test_invoice_receivable_line_carries_its_amount(self):
        """Odoo does not derive a directly-added receivable line's amount, so an
        invoice mirror without the source's debit never balanced."""
        rows = [dict(source_move_line(SRC_MOVE_LINE_ID), credit=1000.0),
                dict(source_move_line(SRC_MOVE_LINE_2_ID, quantity=0.0, price_unit=0.0,
                                      account_id=SRC_RECEIVABLE_ID),
                     display_type='payment_term', debit=1000.0)]
        payload = source_move(state='posted', line_ids=(SRC_MOVE_LINE_ID, SRC_MOVE_LINE_2_ID))
        counts = self._applier(FakeClient(move_lines=rows)).apply_records(MOVE, [payload])
        self.assertEqual(counts['created'], 1)
        move = self._mirror_move()
        self.assertEqual(move.state, 'posted')
        self.assertAlmostEqual(move.amount_total, 1000.0)
        self.assertEqual(len(move.line_ids), 2)

    def test_tax_matches_by_name_with_emirate_alias(self):
        """pgre writes Dubai as 'DB' where the local chart has 'DU'; the rate
        alone cannot choose between two taxes that share it."""
        vals = {'amount': 4.75, 'amount_type': 'percent', 'type_tax_use': 'sale',
                'company_id': self.company.id}
        Tax = self.env['account.tax']
        Tax.create(dict(vals, name='4.75% AZ'))
        dubai = Tax.create(dict(vals, name='4.75% DU'))
        entity = Tax.create(dict(vals, name='4.75% PRED'))
        Tax.create(dict(vals, name='4.75% DU PRED'))
        src = {888101: '4.75% DB', 888102: '4.75%'}
        client = FakeClient()
        client.read = lambda model, ids, fields: [
            {'id': i, 'name': src[i], 'amount': 4.75, 'amount_type': 'percent',
             'type_tax_use': 'sale'} for i in ids]
        applier = self._applier(client)
        self.assertEqual(applier.resolve_taxes([888101], company=self.company), dubai)
        # a plain rate takes the entity's own copy, never another emirate's
        self.assertEqual(applier.resolve_taxes([888102], company=self.company), entity)

    def test_removed_source_line_deletes_mirror_line(self):
        fake = FakeClient(move_lines=[source_move_line()])
        applier = self._applier(fake)
        applier.apply_records(MOVE, [source_move()])
        move = self._mirror_move()
        self.assertEqual(len(move.invoice_line_ids), 1)
        # source line vanishes: empty invoice_line_ids
        applier.apply_records(MOVE, [source_move(line_ids=(), write_date='2026-10-08 08:00:00')])
        self.assertFalse(move.invoice_line_ids)
        self.assertFalse(self.env['pgre.sync.binding'].get_binding(
            'account.move.line', SRC_MOVE_LINE_ID))

    def test_posted_move_lines_never_touched(self):
        fake = FakeClient(move_lines=[source_move_line()])
        applier = self._applier(fake)
        applier.apply_records(MOVE, [source_move(state='posted')])
        move = self._mirror_move()
        line_before = move.line_ids[0].id
        # source now has an extra line; mirror must refuse to touch posted lines
        applier.apply_records(MOVE, [source_move(
            state='posted', line_ids=(SRC_MOVE_LINE_ID, 61099),
            write_date='2026-10-08 08:00:00')])
        binding = self.env['pgre.sync.binding'].get_binding(MOVE, SRC_MOVE_ID)
        self.assertEqual(binding.state, 'needs_review')
        move.invalidate_recordset()
        self.assertEqual(move.line_ids[0].id, line_before)

    def test_local_edit_triggers_conflict_then_source_wins(self):
        fake = FakeClient(move_lines=[source_move_line()])
        applier = self._applier(fake)
        applier.apply_records(MOVE, [source_move()])
        move = self._mirror_move()
        binding = self.env['pgre.sync.binding'].get_binding(MOVE, SRC_MOVE_ID)
        binding.last_applied = '2026-10-07 00:00:00'  # make the guard deterministic
        move.write({'ref': 'locally edited'})  # simulate a VPS-side edit
        counts = applier.apply_records(
            MOVE, [source_move(state='draft', write_date='2026-10-08 08:00:00')])
        self.assertEqual(counts['updated'], 1)
        self.assertEqual(move.ref, '[PHI] INV-5001')
        self.assertEqual(binding.state, 'conflict')
        conflict_log = self.env['pgre.sync.log'].search([
            ('action', '=', 'conflict'), ('pgre_id', '=', SRC_MOVE_ID)])
        self.assertTrue(conflict_log)

    def test_entry_already_migrated_under_tagged_name_is_not_duplicated(self):
        """Migration kept the legacy name as '<name> [TAG]': the sync must not
        book the same entry again when the legacy record is later edited."""
        self._book_migrated_entry('%s [PHI]' % SRC_ENTRY_NAME)
        applier = self._applier(FakeClient())
        counts = applier.apply_records(MOVE, [source_entry_move()])
        self.assertEqual(counts['skipped'], 1)
        self.assertEqual(counts['created'], 0)
        self.assertFalse(self.env['pgre.sync.binding'].get_binding(MOVE, SRC_ENTRY_MOVE_ID))

    def test_dangling_move_binding_with_migrated_twin_is_not_rebuilt(self):
        """Mirrors deleted by hand because the migration already holds the
        entry: the dangling binding must not rebuild a duplicate."""
        self._book_migrated_entry('%s [PHI]' % SRC_ENTRY_NAME)
        self.env['pgre.sync.binding'].bind(MOVE, SRC_ENTRY_MOVE_ID, 999999999, False)
        applier = self._applier(FakeClient())
        counts = applier.apply_records(MOVE, [source_entry_move()])
        self.assertEqual(counts['skipped'], 1)
        self.assertEqual(counts['created'], 0)
        self.assertFalse(self.env['pgre.sync.binding'].get_binding(MOVE, SRC_ENTRY_MOVE_ID))

    def test_same_number_other_partner_entry_is_still_created(self):
        """A native local move that merely reuses the number must not suppress
        a genuine legacy entry."""
        other = self.env['res.partner'].create({'name': 'Someone Else'})
        self._book_migrated_entry(SRC_ENTRY_NAME, partner=other)
        lines = [
            source_entry_line(SRC_ENTRY_LINE_DEBIT_ID, SRC_RECEIVABLE_ID, debit=1000.0),
            source_entry_line(SRC_ENTRY_LINE_CREDIT_ID, SRC_INCOME_ID, credit=1000.0),
        ]
        applier = self._applier(FakeClient(moves=[source_entry_move()], move_lines=lines))
        counts = applier.apply_records(MOVE, [source_entry_move()])
        self.assertEqual(counts['created'], 1)

    def test_legacy_payment_journal_entry_is_left_to_the_payment_path(self):
        """The entry a legacy payment generated is carried by account.payment;
        mirroring it as a standalone entry books the cash twice."""
        record = dict(source_entry_move(), origin_payment_id=[SRC_PAYMENT_ID, SRC_PAYMENT_NAME])
        applier = self._applier(FakeClient())
        counts = applier.apply_records(MOVE, [record])
        self.assertEqual(counts['skipped'], 1)
        self.assertEqual(counts['created'], 0)


class TestApplierPayment(PgreSyncCommon):
    def _mirror_payment(self):
        return self.env['account.payment'].search([('memo', '=', '[PHI] Rcpt 5001')])

    def test_create_and_post_payment(self):
        fake = FakeClient()
        applier = self._applier(fake)
        counts = applier.apply_records(PAYMENT, [source_payment()])
        self.assertEqual(counts['created'], 1)
        payment = self._mirror_payment()
        self.assertEqual(len(payment), 1)
        self.assertEqual(payment.state, 'draft')
        counts = applier.apply_records(PAYMENT, [source_payment(state='posted',
                                                               write_date='2026-10-07 10:00:00')])
        self.assertEqual(counts['updated'], 1)
        # Odoo 19 dropped account.payment's 'posted' state: posting lands on
        # 'in_process' until the liquidity line is fully reconciled, then 'paid'.
        self.assertIn(payment.state, ('in_process', 'paid'))

    def test_canceled_source_without_mirror_creates_nothing(self):
        """pgre payments say 'canceled'; only 'cancel' was matched, so a cancelled
        receipt with no mirror was created as a draft payment."""
        counts = self._applier(FakeClient()).apply_records(
            PAYMENT, [source_payment(state='canceled')])
        self.assertEqual((counts['skipped'], counts['created']), (1, 0))
        self.assertFalse(self._mirror_payment())

    def test_receipt_held_by_a_local_payment_is_not_duplicated(self):
        """Local receipts (not created by the sync) carry the legacy number on
        their entry; skipping every payment entry as a twin booked them again."""
        local = self.env['account.payment'].create({
            'payment_type': 'inbound', 'partner_type': 'customer', 'partner_id': self.buyer.id,
            'amount': 500.0, 'journal_id': self.bank_journal.id, 'date': '2026-10-07'})
        local.action_post()
        local.move_id.ref = 'Old Name: %s' % SRC_PAYMENT_NAME
        counts = self._applier(FakeClient()).apply_records(
            PAYMENT, [source_payment(state='paid')])
        self.assertEqual((counts['skipped'], counts['created']), (1, 0))
        self.assertFalse(self._mirror_payment())

    def test_queued_payment_found_booked_leaves_the_queue(self):
        """A queued (never applied) payment that turns out to be booked already
        must leave the retry queue, or it is retried every day forever."""
        self._book_raw_move()
        self.env['pgre.sync.binding'].create({
            'model': PAYMENT, 'pgre_id': SRC_PAYMENT_ID, 'vps_id': False,
            'state': 'needs_review', 'last_error': 'not balanced'})
        counts = self._applier(FakeClient()).apply_records(PAYMENT, [source_payment()])
        self.assertEqual(counts['skipped'], 1)
        self.assertFalse(self.env['pgre.sync.binding'].get_binding(PAYMENT, SRC_PAYMENT_ID))

    def test_cancelled_source_deletes_draft_mirror(self):
        fake = FakeClient()
        applier = self._applier(fake)
        applier.apply_records(PAYMENT, [source_payment()])
        payment = self._mirror_payment()
        counts = applier.apply_records(
            PAYMENT, [source_payment(state='cancel', write_date='2026-10-07 11:00:00')])
        self.assertEqual(counts['deleted'], 1)
        self.assertFalse(payment.exists())
        self.assertFalse(self.env['pgre.sync.binding'].get_binding(PAYMENT, SRC_PAYMENT_ID))

    def _book_raw_move(self, amount=500.0, name=None):
        """Book a receipt as a raw journal entry, the way the bulk import did."""
        name = name or SRC_PAYMENT_NAME
        suspense = self.bank_journal.suspense_account_id
        self.assertTrue(suspense, 'bank journal needs a suspense account')
        move = self.env['account.move'].sudo().create({
            'name': name,
            'date': '2026-10-07',
            'journal_id': self.bank_journal.id,
            'company_id': self.company.id,
            'ref': 'Token Money',
            'line_ids': [
                (0, 0, {'account_id': self.receivable.id, 'partner_id': self.buyer.id,
                        'credit': amount, 'name': 'receipt'}),
                (0, 0, {'account_id': suspense.id, 'partner_id': self.buyer.id,
                        'debit': amount, 'name': 'receipt'}),
            ],
        })
        move.action_post()
        return move

    def test_raw_move_receipt_is_not_duplicated(self):
        """A receipt already booked as a raw account.move must not be created
        again as an account.payment (the bulk-import duplicate)."""
        self._book_raw_move()
        applier = self._applier(FakeClient())
        counts = applier.apply_records(PAYMENT, [source_payment()])
        self.assertEqual(counts['skipped'], 1)
        self.assertEqual(counts['created'], 0)
        self.assertEqual(self.env['account.payment'].sudo().search_count(
            [('memo', '=', '[PHI] Rcpt 5001')]), 0)

    def test_payment_whose_entry_is_mirrored_is_not_duplicated(self):
        """The move path once mirrored payment entries under a local number;
        the payment's own move_id is then the only link, and it must stop the
        payment from booking the receipt a second time."""
        mirror = self._book_raw_move(name='SYNC-MIRROR-%s' % RUN_TAG)
        self.env['pgre.sync.binding'].bind(MOVE, 888201, mirror.id, False)
        record = dict(source_payment(), move_id=[888201, 'PBNK8/2026/00304'])
        counts = self._applier(FakeClient()).apply_records(PAYMENT, [record])
        self.assertEqual(counts['skipped'], 1)
        self.assertEqual(counts['created'], 0)

    def test_payment_whose_entry_mirror_was_deleted_is_parked(self):
        """A mirror binding whose local move is gone must not let the payment
        through: the move path would rebuild the entry next and book it twice."""
        self.env['pgre.sync.binding'].bind(MOVE, 888202, 999999999, False)
        record = dict(source_payment(), move_id=[888202, 'PBNK8/2026/00305'])
        counts = self._applier(FakeClient()).apply_records(PAYMENT, [record])
        self.assertEqual(counts['parked'], 1)
        self.assertEqual(counts['created'], 0)

    def test_raw_move_guard_does_not_bind_a_move_id(self):
        """The guard must not leave a move-anchored binding behind: vps_id is
        read back as an account.payment id, so that binding would be rebuilt
        (and the receipt duplicated) on the following poll."""
        self._book_raw_move()
        applier = self._applier(FakeClient())
        applier.apply_records(PAYMENT, [source_payment()])
        self.assertFalse(
            self.env['pgre.sync.binding'].get_binding(PAYMENT, SRC_PAYMENT_ID),
            'A move-anchored binding would be treated as dangling and rebuilt')

    def test_second_differing_receipt_is_still_created(self):
        """Only an exact name+company+journal+amount match suppresses creation;
        a genuinely different receipt must still be imported."""
        self._book_raw_move(amount=123.0)
        applier = self._applier(FakeClient())
        counts = applier.apply_records(PAYMENT, [source_payment()])
        self.assertEqual(counts['created'], 1)
        self.assertEqual(len(self._mirror_payment()), 1)

    def test_draft_move_does_not_suppress_creation(self):
        """An unposted entry is not proof the receipt was booked, so it must not
        suppress creation."""
        suspense = self.bank_journal.suspense_account_id
        self.env['account.move'].sudo().create({
            'name': SRC_PAYMENT_NAME, 'date': '2026-10-07', 'journal_id': self.bank_journal.id,
            'company_id': self.company.id,
            'line_ids': [
                (0, 0, {'account_id': self.receivable.id, 'credit': 500.0}),
                (0, 0, {'account_id': suspense.id, 'debit': 500.0}),
            ],
        })
        applier = self._applier(FakeClient())
        counts = applier.apply_records(PAYMENT, [source_payment()])
        self.assertEqual(counts['created'], 1)

    def test_dangling_payment_binding_does_not_duplicate(self):
        """A binding pointing at a missing payment must not be rebuilt blindly
        when an equivalent journal entry already exists."""
        self._book_raw_move()
        self.env['pgre.sync.binding'].bind(PAYMENT, SRC_PAYMENT_ID, 987654, False)
        applier = self._applier(FakeClient())
        counts = applier.apply_records(PAYMENT, [source_payment()])
        self.assertEqual(counts['skipped'], 1)
        self.assertEqual(counts['created'], 0)
        self.assertEqual(self.env['account.payment'].sudo().search_count(
            [('memo', '=', '[PHI] Rcpt 5001')]), 0)

    def test_deleted_payment_with_nothing_else_booking_it_is_parked(self):
        """A mirror deleted by hand with no other local copy: rebuilding it would
        override that decision, so it is parked for a human."""
        self.env['pgre.sync.binding'].bind(PAYMENT, SRC_PAYMENT_ID, 987655, False)
        counts = self._applier(FakeClient()).apply_records(PAYMENT, [source_payment()])
        self.assertEqual((counts['parked'], counts['created']), (1, 0))
        binding = self.env['pgre.sync.binding'].get_binding(PAYMENT, SRC_PAYMENT_ID)
        self.assertEqual((binding.vps_id, binding.state), (987655, 'needs_review'))

    def test_receipt_migrated_under_new_number_is_not_duplicated(self):
        """The migration renumbered receipts and kept the legacy name only in
        the ref ('Old Name: ...'), on a differently coded journal."""
        self._book_migrated_entry('PBNK9/2026/00011', ref='[PHI] Rcpt | Old Name: %s' % SRC_PAYMENT_NAME, amount=500.0)
        applier = self._applier(FakeClient())
        counts = applier.apply_records(PAYMENT, [source_payment()])
        self.assertEqual(counts['skipped'], 1)
        self.assertEqual(counts['created'], 0)

    def test_old_name_of_a_longer_number_does_not_suppress_creation(self):
        self._book_migrated_entry('PBNK9/2026/00011', ref='Old Name: %s0' % SRC_PAYMENT_NAME, amount=500.0)
        counts = self._applier(FakeClient()).apply_records(PAYMENT, [source_payment()])
        self.assertEqual(counts['created'], 1)

