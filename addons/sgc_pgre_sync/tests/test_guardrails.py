# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Guardrails A1-A7 and Phase B: business-field conflicts, draft-source freeze,
sticky needs_review, cancel-then-recreate parking, the same-key worklist, the
cash/bank refusal and the copy of PGRE's payment allocations."""

from odoo.addons.sgc_pgre_sync.services.reconciler import (
    liquidity_refusal,
    same_key_groups,
)

from .common import (
    FakeClient,
    PgreSyncCommon,
    SRC_MOVE_ID,
    SRC_PAYMENT_ID,
    SRC_PAYMENT_NAME,
    SRC_RECEIVABLE_ID,
    source_move,
    source_move_line,
    source_payment,
)

MOVE = 'account.move'
PAYMENT = 'account.payment'
OLD = '2026-10-07 00:00:00'  # makes the conflict guard deterministic
NEW = '2026-10-08 09:00:00'


class AllocationClient(FakeClient):
    """Answers the read-only queries the allocation matcher makes on PGRE."""

    def __init__(self, payment, payment_line_ids, partials, counterparts, document):
        super().__init__()
        self.payment = payment
        self.payment_line_ids = payment_line_ids
        self.partials = partials
        self.counterparts = counterparts
        self.document = document

    def search_read(self, model, domain, fields, order=None, batch=500, context=None):
        if model == 'account.payment':
            if domain[0][2] == getattr(self, 'bad_id', None):
                raise RuntimeError('RPC error: source unreachable')
            return [dict(self.payment)]
        if model == 'account.partial.reconcile':
            return [dict(row) for row in self.partials]
        if model == 'account.move.line':
            for leaf in domain:
                if leaf[0] == 'move_id':
                    return [{'id': line_id} for line_id in self.payment_line_ids]
                if leaf[0] == 'id':
                    return [dict(self.counterparts[i]) for i in leaf[2]
                            if i in self.counterparts]
            return []
        if model == 'account.move':
            ids = [leaf[2] for leaf in domain if leaf[0] == 'id']
            if ids and ids[0] == self.document['id']:
                return [dict(self.document)]
            return []
        return []


class TestGuardrails(PgreSyncCommon):
    # -- helpers -----------------------------------------------------------
    def _mirror_payment(self, **over):
        record = dict(source_payment(state='posted'), **over)
        applier = self._applier(FakeClient())
        applier.apply_records(PAYMENT, [record])
        binding = self.env['pgre.sync.binding'].get_binding(PAYMENT, SRC_PAYMENT_ID)
        payment = self.env['account.payment'].browse(binding.vps_id)
        self.assertIn(payment.state, ('in_process', 'paid'))
        return applier, binding, payment

    def _mirror_move(self):
        applier = self._applier(FakeClient(move_lines=[source_move_line()]))
        applier.apply_records(MOVE, [source_move(state='posted')])
        binding = self.env['pgre.sync.binding'].get_binding(MOVE, SRC_MOVE_ID)
        return applier, binding, self.env['account.move'].browse(binding.vps_id)

    def _conflicts(self, pgre_id):
        return self.env['pgre.sync.log'].search([
            ('action', '=', 'conflict'), ('pgre_id', '=', pgre_id)])

    def _parked(self, pgre_id):
        """Why the matcher parked this payment ('' when it did not)."""
        return '\n'.join(log.summary for log in self._conflicts(pgre_id))

    def _other_liquidity_account(self):
        """A cash/bank account that is not the bank journal's own account."""
        Account = self.env['account.account']
        default = self.bank_journal.default_account_id
        other = Account.search([('account_type', 'in', ('asset_cash', 'asset_bank')),
                                ('id', '!=', default.id)], limit=1)
        if other:
            return other
        vals = {'name': 'PGRESync Cash', 'code': 'SYNCSH',
                'account_type': 'asset_cash'}
        if 'company_ids' in Account._fields:
            vals['company_ids'] = [(6, 0, [self.company.id])]
        else:
            vals['company_id'] = self.company.id
        return Account.create(vals)

    def _ensure_bank_account(self):
        if not self.bank_journal.default_account_id:
            self.bank_journal.default_account_id = self._other_liquidity_account()

    def _bill_and_payment(self, destination=None, amount=100.0):
        """A posted vendor bill and a posted outbound payment for it."""
        self._ensure_bank_account()
        vendor = self.env['res.partner'].create({'name': 'Test Vendor'})
        expense = self.env['account.account'].search(
            [('account_type', '=', 'expense')], limit=1)
        bill = self.env['account.move'].create({
            'move_type': 'in_invoice',
            'partner_id': vendor.id,
            'invoice_date': '2026-10-07',
            'date': '2026-10-07',
            'invoice_line_ids': [(0, 0, {'name': 'Service', 'quantity': 1,
                                         'price_unit': amount,
                                         'account_id': expense.id})],
        })
        bill.action_post()
        payable = bill.line_ids.filtered(
            lambda l: l.account_id.account_type == 'liability_payable')
        self.assertEqual(len(payable), 1)
        payment = self.env['account.payment'].create({
            'payment_type': 'outbound',
            'partner_type': 'supplier',
            'partner_id': vendor.id,
            'amount': amount,
            'date': '2026-10-07',
            'journal_id': self.bank_journal.id,
            'destination_account_id': (destination or payable.account_id).id,
        })
        payment.action_post()
        return bill, payment, payable

    def _allocation_client(self, pgre_payment_id, pgre_bill_id, amount=100.0,
                           bad_id=None):
        pay_line_id, doc_line_id = 8811, 8821
        client = AllocationClient(
            payment={'id': pgre_payment_id, 'move_id': [8801, 'PAY/001'],
                     'reconciled_invoice_ids': [], 'reconciled_bill_ids': [pgre_bill_id]},
            payment_line_ids=[pay_line_id],
            # PGRE returns the move ids of a partial reconcile as [id, name]
            # pairs, like every many2one: the matcher must not send them back
            # as ids.
            partials=[{'debit_move_id': [pay_line_id, 'PAY/001 line'],
                       'credit_move_id': [doc_line_id, 'BILL/001 line'],
                       'amount': amount}],
            counterparts={doc_line_id: {'id': doc_line_id,
                                        'move_id': [pgre_bill_id, 'BILL/001']}},
            document={'id': pgre_bill_id, 'move_type': 'in_invoice', 'state': 'posted',
                      'ref': '', 'partner_id': [9101, 'Test Vendor'],
                      'company_id': [1, self.company.name],
                      'currency_id': [1, self.company.currency_id.name],
                      'amount_total': amount})
        client.bad_id = bad_id
        return client

    # -- A1 ----------------------------------------------------------------
    def test_reconciled_payment_is_not_flagged_as_conflict(self):
        applier, binding, payment = self._mirror_payment(
            destination_account_id=[SRC_RECEIVABLE_ID, 'Receivable'])
        entry = self._book_migrated_entry('SYNC-ENTRY-%s' % SRC_PAYMENT_NAME,
                                          amount=500.0)
        pay_line = payment.move_id.line_ids.filtered(
            lambda l: l.account_id == self.receivable)
        doc_line = entry.line_ids.filtered(lambda l: l.account_id == self.receivable)
        self.assertEqual(len(pay_line), 1,
                         'the payment counterpart must sit on the receivable account')
        (pay_line | doc_line).reconcile()
        self.assertTrue(doc_line.reconciled)
        binding.last_applied = OLD
        counts = applier.apply_records(
            PAYMENT, [source_payment(state='posted', write_date=NEW)])
        self.assertEqual((counts['errors'], counts['parked']), (0, 0))
        self.assertEqual(binding.state, 'synced')
        self.assertFalse(self._conflicts(SRC_PAYMENT_ID))

    def test_local_edit_of_a_mirrored_field_is_flagged(self):
        applier, binding, payment = self._mirror_payment()
        binding.last_applied = OLD
        payment.write({'memo': 'edited by hand'})
        counts = applier.apply_records(
            PAYMENT, [source_payment(state='posted', write_date=NEW)])
        self.assertEqual((counts['errors'], counts['parked']), (0, 0))
        self.assertEqual(binding.state, 'conflict')
        self.assertTrue(self._conflicts(SRC_PAYMENT_ID))

    # -- A2 ----------------------------------------------------------------
    def test_draft_source_writes_nothing_to_a_posted_payment(self):
        applier, binding, payment = self._mirror_payment()
        binding.last_applied = OLD
        memo = payment.memo
        counts = applier.apply_records(
            PAYMENT, [source_payment(state='draft', write_date=NEW)])
        self.assertEqual(counts['parked'], 1)
        self.assertIn(payment.state, ('in_process', 'paid'))
        self.assertEqual(payment.memo, memo)
        self.assertEqual(binding.state, 'needs_review')

    def test_draft_source_writes_nothing_to_a_posted_move(self):
        applier, binding, move = self._mirror_move()
        binding.last_applied = OLD
        ref = move.ref
        counts = applier.apply_records(
            MOVE, [source_move(state='draft', write_date=NEW)])
        self.assertEqual(counts['parked'], 1)
        self.assertEqual(move.state, 'posted')
        self.assertEqual(move.ref, ref)
        self.assertEqual(binding.state, 'needs_review')

    # -- A3 ----------------------------------------------------------------
    def test_needs_review_survives_a_later_apply_and_can_be_resolved(self):
        applier, binding, payment = self._mirror_payment()
        binding.last_applied = OLD
        applier.apply_records(PAYMENT, [source_payment(state='draft', write_date=NEW)])
        self.assertEqual(binding.state, 'needs_review')
        binding.last_applied = OLD
        counts = applier.apply_records(
            PAYMENT, [source_payment(state='posted', write_date=NEW)])
        self.assertEqual((counts['errors'], counts['parked']), (0, 0))
        self.assertEqual(binding.state, 'needs_review')
        self.assertTrue(binding.action_resolve_review())
        self.assertEqual(binding.state, 'synced')
        self.assertFalse(binding.last_error)

    # -- A4 ----------------------------------------------------------------
    def test_cancel_then_recreate_does_not_book_the_cash_twice(self):
        applier, binding, payment = self._mirror_payment()
        binding.state = 'deleted_source'  # the PGRE twin was cancelled and removed
        new_id = self.unique_pgre_id(PAYMENT)
        recreated = dict(source_payment(state='posted'), id=new_id,
                         name='%s-R' % SRC_PAYMENT_NAME)
        counts = applier.apply_records(PAYMENT, [recreated])
        self.assertEqual(counts['parked'], 1)
        self.assertEqual(self.env['account.payment'].search_count([
            ('partner_id', '=', self.buyer.id), ('amount', '=', 500.0),
            ('date', '=', '2026-10-07')]), 1)
        self.assertFalse(self.env['pgre.sync.binding'].get_binding(PAYMENT, new_id))
        self.assertTrue(self._conflicts(new_id))

    # -- A5 ----------------------------------------------------------------
    def test_same_key_sweep_reports_look_alikes_and_cancels_nothing(self):
        vals = {'payment_type': 'inbound', 'partner_type': 'customer',
                'partner_id': self.buyer.id, 'amount': 321.0, 'date': '2026-10-09',
                'journal_id': self.bank_journal.id}
        payments = self.env['account.payment'].create([dict(vals), dict(vals)])
        groups = same_key_groups(self.env, PAYMENT)
        ids = {i for group in groups for i in group['ids']}
        self.assertTrue(set(payments.ids) <= ids)
        self.assertTrue(all(payment.exists() for payment in payments))

    # -- A6 ----------------------------------------------------------------
    def test_cash_or_bank_line_is_never_reconciled(self):
        self._ensure_bank_account()
        bill, payment, payable = self._bill_and_payment(
            destination=self._other_liquidity_account())
        self.assertTrue(liquidity_refusal(payment.move_id.line_ids))
        pgre_payment_id = self.unique_pgre_id(PAYMENT)
        pgre_bill_id = self.unique_pgre_id(MOVE)
        self.env['pgre.sync.binding'].bind(PAYMENT, pgre_payment_id, payment.id, False)
        self.env['pgre.sync.binding'].bind(MOVE, pgre_bill_id, bill.id, False)
        applier = self._applier(
            self._allocation_client(pgre_payment_id, pgre_bill_id))
        self.assertEqual(applier.match_allocations(pgre_payment_id), 0)
        self.assertFalse(payable.reconciled)
        # Odoo 19 puts the cash side of a payment on the outstanding account,
        # so the cash destination is the only reason this payment has no
        # receivable/payable line to allocate.
        self.assertIn('no receivable/payable line',
                      self._parked(pgre_payment_id))

    # -- Phase B -----------------------------------------------------------
    def test_allocation_is_applied_when_the_counterpart_resolves(self):
        bill, payment, payable = self._bill_and_payment()
        pgre_payment_id = self.unique_pgre_id(PAYMENT)
        pgre_bill_id = self.unique_pgre_id(MOVE)
        self.env['pgre.sync.binding'].bind(PAYMENT, pgre_payment_id, payment.id, False)
        self.env['pgre.sync.binding'].bind(MOVE, pgre_bill_id, bill.id, False)
        applier = self._applier(
            self._allocation_client(pgre_payment_id, pgre_bill_id))
        self.assertEqual(applier.match_allocations(pgre_payment_id), 1,
                         self._parked(pgre_payment_id))
        self.assertTrue(payable.reconciled)

    def test_allocation_is_parked_when_the_counterpart_does_not_resolve(self):
        bill, payment, payable = self._bill_and_payment()
        pgre_payment_id = self.unique_pgre_id(PAYMENT)
        pgre_bill_id = self.unique_pgre_id(MOVE)
        self.env['pgre.sync.binding'].bind(PAYMENT, pgre_payment_id, payment.id, False)
        applier = self._applier(
            self._allocation_client(pgre_payment_id, pgre_bill_id))
        self.assertEqual(applier.match_allocations(pgre_payment_id), 0)
        self.assertFalse(payable.reconciled)
        self.assertIn('no local counterpart', self._parked(pgre_payment_id))

    def test_allocation_is_parked_when_the_amount_differs(self):
        bill, payment, payable = self._bill_and_payment()
        pgre_payment_id = self.unique_pgre_id(PAYMENT)
        pgre_bill_id = self.unique_pgre_id(MOVE)
        self.env['pgre.sync.binding'].bind(PAYMENT, pgre_payment_id, payment.id, False)
        self.env['pgre.sync.binding'].bind(MOVE, pgre_bill_id, bill.id, False)
        applier = self._applier(
            self._allocation_client(pgre_payment_id, pgre_bill_id, amount=40.0))
        self.assertEqual(applier.match_allocations(pgre_payment_id), 0)
        self.assertFalse(payable.reconciled)
        self.assertIn('PGRE allocated', self._parked(pgre_payment_id))

    def test_draft_payment_is_parked_not_reconciled(self):
        bill, payment, payable = self._bill_and_payment()
        payment.move_id.button_draft()
        pgre_payment_id = self.unique_pgre_id(PAYMENT)
        pgre_bill_id = self.unique_pgre_id(MOVE)
        self.env['pgre.sync.binding'].bind(PAYMENT, pgre_payment_id, payment.id, False)
        self.env['pgre.sync.binding'].bind(MOVE, pgre_bill_id, bill.id, False)
        applier = self._applier(
            self._allocation_client(pgre_payment_id, pgre_bill_id))
        self.assertEqual(applier.match_allocations(pgre_payment_id), 0)
        self.assertFalse(payable.reconciled)
        self.assertIn('not posted', self._parked(pgre_payment_id))

    def test_one_unreadable_payment_does_not_abort_the_sweep(self):
        bill, payment, payable = self._bill_and_payment()
        _, other_payment, other_payable = self._bill_and_payment()
        good = self.unique_pgre_id(PAYMENT)
        self.env['pgre.sync.binding'].bind(PAYMENT, good, payment.id, False)
        bad = self.unique_pgre_id(PAYMENT)
        self.env['pgre.sync.binding'].bind(PAYMENT, bad, other_payment.id, False)
        pgre_bill_id = self.unique_pgre_id(MOVE)
        self.env['pgre.sync.binding'].bind(MOVE, pgre_bill_id, bill.id, False)
        applier = self._applier(
            self._allocation_client(good, pgre_bill_id, bad_id=bad))
        totals = applier.match_all_allocations(pgre_ids=[good, bad])
        self.assertEqual((totals['applied'], totals['errors']), (1, 1))
        self.assertTrue(payable.reconciled)
        self.assertFalse(other_payable.reconciled)

    def test_already_allocated_payment_is_not_read_again(self):
        bill, payment, payable = self._bill_and_payment()
        pgre_payment_id = self.unique_pgre_id(PAYMENT)
        pgre_bill_id = self.unique_pgre_id(MOVE)
        self.env['pgre.sync.binding'].bind(PAYMENT, pgre_payment_id, payment.id, False)
        self.env['pgre.sync.binding'].bind(MOVE, pgre_bill_id, bill.id, False)
        applier = self._applier(
            self._allocation_client(pgre_payment_id, pgre_bill_id))
        self.assertEqual(applier.match_allocations(pgre_payment_id), 1,
                         self._parked(pgre_payment_id))
        self.assertEqual(applier.match_allocations(pgre_payment_id), 0)
        self.assertFalse(self._conflicts(pgre_payment_id))

    def test_customer_invoice_is_resolved_through_its_contract(self):
        """A PGRE customer invoice resolves by the OC reference in its ref.

        env.get() returns an EMPTY recordset for a model that exists and None
        only for a missing one, so testing the contract model for truthiness
        parked every customer invoice as 'no OC contract reference'.
        """
        unit = self.env['property.details'].create({'name': 'Sync Unit'})
        contract = self.env['sale.contract'].create({
            'name': 'OC/2026/9001', 'property_id': unit.id,
            'buyer_id': self.buyer.id, 'pgre_contract_no': 'OC/2026/9001'})
        Move = self.env['account.move']
        linked = 'sgc_sale_contract_id' in Move._fields
        vals = {'move_type': 'out_invoice', 'partner_id': self.buyer.id,
                'invoice_date': '2026-10-07', 'date': '2026-10-07',
                'invoice_line_ids': [(0, 0, {'name': 'Installment', 'quantity': 1,
                                             'price_unit': 100.0})]}
        if linked:
            vals['sgc_sale_contract_id'] = contract.id
        invoice = Move.create(vals)
        invoice.action_post()
        # bound_only=False: this test is about the inference itself; the default
        # gate holds it (see the test below).
        applier = self._applier(FakeClient(), bound_only=False)
        source = {'id': self.unique_pgre_id(MOVE), 'move_type': 'out_invoice',
                  'ref': 'INV/2026/00022 - OC/2026/9001 - Installment 1',
                  'amount_total': 100.0}
        move, reason = applier.resolve_counterpart(source)
        if linked:
            self.assertEqual(move, invoice, reason)
        else:
            # sgc_sales_compliance_gate is not installed on the scratch
            # database: the lookup must still get past the contract model.
            self.assertEqual(reason, 'account.move has no sgc_sale_contract_id')

    def test_equal_installments_are_told_apart_by_pgre_invoice_date(self):
        """Same contract, same amount, three invoices: only the date tells them apart.

        Two of the three share a date, so a date that is not unique must park
        rather than pick the first row - picking one would reconcile the
        receipt against the wrong installment.
        """
        unit = self.env['property.details'].create({'name': 'Sync Unit 2'})
        contract = self.env['sale.contract'].create({
            'name': 'OC/2026/9002', 'property_id': unit.id,
            'buyer_id': self.buyer.id, 'pgre_contract_no': 'OC/2026/9002'})
        Move = self.env['account.move']
        linked = 'sgc_sale_contract_id' in Move._fields

        def invoice(date):
            vals = {'move_type': 'out_invoice', 'partner_id': self.buyer.id,
                    'invoice_date': date, 'date': date,
                    'invoice_line_ids': [(0, 0, {'name': 'Installment', 'quantity': 1,
                                                 'price_unit': 100.0})]}
            if linked:
                vals['sgc_sale_contract_id'] = contract.id
            move = Move.create(vals)
            move.action_post()
            return move

        first, twin, later = (invoice('2026-10-07'), invoice('2026-10-07'),
                              invoice('2026-11-07'))
        applier = self._applier(FakeClient(), bound_only=False)
        # The rule itself, on any database: it is the only thing that decides
        # which installment a receipt is allocated to.
        self.assertEqual(applier.narrow_by_invoice_date(
            first | twin | later, {'invoice_date': '2026-11-07'}), later)
        self.assertEqual(applier.narrow_by_invoice_date(
            first | twin | later, {'invoice_date': '2026-10-07'}), first | twin)
        self.assertFalse(applier.narrow_by_invoice_date(first | twin | later, {}))
        if not linked:
            return
        source = {'id': self.unique_pgre_id(MOVE), 'move_type': 'out_invoice',
                  'ref': 'INV/2026/00023 - OC/2026/9002 - Installment 3',
                  'amount_total': 100.0, 'invoice_date': '2026-11-07'}
        move, reason = applier.resolve_counterpart(source)
        self.assertEqual(move, later, reason)
        move, reason = applier.resolve_counterpart(dict(source, invoice_date='2026-10-07'))
        self.assertFalse(move)
        self.assertIn('PGRE invoice date', reason)
        move, reason = applier.resolve_counterpart(dict(source, invoice_date='2026-12-07'))
        self.assertFalse(move)
        self.assertIn('3 local invoices match', reason)

    def test_contract_inference_is_held_under_the_default_gate(self):
        """Owner's rule (8 Dec): only the highest-confidence tier is copied.

        A PGRE customer invoice that merely matches a contract and an amount is
        an inference, so the default gate holds it for a person; the same
        document with a binding to the local invoice is copied.
        """
        unit = self.env['property.details'].create({'name': 'Sync Unit 3'})
        contract = self.env['sale.contract'].create({
            'name': 'OC/2026/9003', 'property_id': unit.id,
            'buyer_id': self.buyer.id, 'pgre_contract_no': 'OC/2026/9003'})
        Move = self.env['account.move']
        vals = {'move_type': 'out_invoice', 'partner_id': self.buyer.id,
                'invoice_date': '2026-10-07', 'date': '2026-10-07',
                'invoice_line_ids': [(0, 0, {'name': 'Installment', 'quantity': 1,
                                             'price_unit': 100.0})]}
        if 'sgc_sale_contract_id' in Move._fields:
            vals['sgc_sale_contract_id'] = contract.id
        invoice = Move.create(vals)
        invoice.action_post()
        source = {'id': self.unique_pgre_id(MOVE), 'move_type': 'out_invoice',
                  'ref': 'INV/2026/00024 - OC/2026/9003 - Installment 1',
                  'amount_total': 100.0}
        applier = self._applier(FakeClient())
        move, reason = applier.resolve_counterpart(source)
        self.assertFalse(move)
        self.assertIn('held for review', reason)
        self.env['pgre.sync.binding'].bind(MOVE, source['id'], invoice.id, False)
        move, reason = applier.resolve_counterpart(source)
        self.assertEqual(move, invoice, reason)

    # -- A7 ----------------------------------------------------------------
    def test_held_source_document_is_parked(self):
        bill, payment, payable = self._bill_and_payment()
        pgre_payment_id = self.unique_pgre_id(PAYMENT)
        pgre_bill_id = self.unique_pgre_id(MOVE)
        self.env['pgre.sync.binding'].bind(PAYMENT, pgre_payment_id, payment.id, False)
        self.env['pgre.sync.binding'].bind(MOVE, pgre_bill_id, bill.id, False)
        self._set_param('pgre_sync.hold.account.move', str(pgre_bill_id))
        applier = self._applier(
            self._allocation_client(pgre_payment_id, pgre_bill_id))
        self.assertEqual(applier.match_allocations(pgre_payment_id), 0)
        self.assertFalse(payable.reconciled)
        self.assertIn('hold list', self._conflicts(pgre_payment_id)[0].summary)
