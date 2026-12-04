# -*- coding: utf-8 -*-
"""4 Dec 2026: a PGRE correction on a posted entry (a line moved to another
account) is copied onto the local copy, without touching receivable lines or
anything already matched."""

from .common import (
    FakeClient,
    PgreSyncCommon,
    SRC_INCOME_ID,
    SRC_MOVE_ID,
    SRC_MOVE_LINE_ID,
    SRC_MOVE_LINE_2_ID,
    SRC_PARTNER_ID,
    SRC_RECEIVABLE_ID,
    source_move,
    source_move_line,
)

SRC_UNEARNED_ID = 3003


class TestPostedWatch(PgreSyncCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.unearned = cls.env['account.account'].create({
            'name': 'PGRESync Unearned', 'code': '249991', 'account_type': 'liability_non_current'})
        cls.env['pgre.sync.binding'].bind('account.account', SRC_UNEARNED_ID, cls.unearned.id, False)

    def _rows(self, income_line, receivable_line, account):
        return [dict(source_move_line(income_line), account_id=account, debit=0.0, credit=1000.0),
                dict(source_move_line(receivable_line, quantity=0.0, price_unit=0.0),
                     account_id=[SRC_RECEIVABLE_ID, 'Accounts Receivable'],
                     display_type='payment_term', debit=1000.0, credit=0.0)]

    def _snapshot(self, move):
        return sorted((l.id, round(l.balance, 2), l.reconciled) for l in move.line_ids), move.amount_residual

    def test_bound_mirror_takes_the_new_account(self):
        rows = self._rows(SRC_MOVE_LINE_ID, SRC_MOVE_LINE_2_ID, [SRC_INCOME_ID, 'Income'])
        self._applier(FakeClient(move_lines=rows)).apply_records('account.move', [source_move(
            state='posted', line_ids=(SRC_MOVE_LINE_ID, SRC_MOVE_LINE_2_ID))])
        move = self.env['account.move'].search([('ref', 'like', 'INV-5001')])
        self.assertEqual(move.state, 'posted')
        income_line = move.line_ids.filtered(lambda l: l.account_id == self.income)
        receivable = move.line_ids - income_line
        before = self._snapshot(move)

        moved = self._rows(SRC_MOVE_LINE_ID, SRC_MOVE_LINE_2_ID, [SRC_UNEARNED_ID, 'PGRESync Unearned'])
        record = dict(source_move(state='posted'), line_ids=[SRC_MOVE_LINE_ID, SRC_MOVE_LINE_2_ID])
        # dry run changes nothing
        self._applier(FakeClient(move_lines=moved), dry_run=True).correct_posted(record)
        self.assertEqual(income_line.account_id, self.income)

        self.assertEqual(self._applier(FakeClient(move_lines=moved)).correct_posted(record), 'updated')
        self.assertEqual(income_line.account_id, self.unearned)
        self.assertEqual(receivable.account_id, self.receivable)
        self.assertEqual(self._snapshot(move), before)

    def test_odoo_own_invoice_for_the_installment_is_corrected(self):
        invoice = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': self.buyer.id, 'journal_id': self.journal.id,
            'invoice_date': '2026-10-07', 'ref': 'OC/2026/9991 - Installment 1',
            'invoice_line_ids': [(0, 0, {'name': 'SC/1 - Installment 1', 'quantity': 1,
                                         'price_unit': 1000.0, 'account_id': self.income.id})]})
        invoice.action_post()
        term = invoice.line_ids.filtered(lambda l: l.display_type == 'payment_term')
        term_account = term.account_id
        before = self._snapshot(invoice)
        rows = self._rows(62001, 62002, [SRC_UNEARNED_ID, 'PGRESync Unearned'])
        record = {'id': SRC_MOVE_ID + 77, 'name': 'INV/2026/99991', 'move_type': 'out_invoice',
                  'state': 'posted', 'company_id': False, 'partner_id': [SRC_PARTNER_ID, 'Test Buyer'],
                  'ref': 'OC/2026/9991 - Installment 1', 'amount_total': 1000.0,
                  'line_ids': [62001, 62002], 'write_date': '2026-12-04 08:00:00'}
        # lines PGRE did not edit after the last check are left alone
        self.assertEqual(self._applier(FakeClient(move_lines=rows)).correct_posted(
            record, since='2026-12-05 00:00:00'), 'skipped')
        self.assertEqual(invoice.invoice_line_ids.account_id, self.income)
        self.assertEqual(self._applier(FakeClient(move_lines=rows)).correct_posted(record), 'updated')
        product = invoice.invoice_line_ids
        self.assertEqual(product.account_id, self.unearned)
        self.assertEqual(term.account_id, term_account)
        self.assertEqual(self._snapshot(invoice), before)
        # no binding is created: Odoo's invoice stays Odoo's own
        self.assertFalse(self.env['pgre.sync.binding'].search(
            [('model', '=', 'account.move'), ('vps_id', '=', invoice.id)]))
