import io
import zipfile
from datetime import timedelta

from odoo import fields
from odoo.exceptions import RedirectWarning, UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.sgc_pdc_management.controllers.main import receipts_zip
from odoo.addons.sgc_pdc_management.wizard.pdc_generate_wizard import cheque_numbers


@tagged('post_install', '-at_install')
class TestPdcAccounting(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.partner = cls.env['res.partner'].create({'name': 'PDC Buyer', 'email': 'buyer@example.com'})
        cls.journal = cls.env['account.journal'].search(
            [('type', '=', 'bank'), ('company_id', '=', cls.company.id)], limit=1)
        Account = cls.env['account.account']
        cls.pdc_in = Account.create({'name': 'PDC Receivable (test)', 'code': 'PDCT01',
                                     'account_type': 'asset_current', 'reconcile': True})
        cls.pdc_out = Account.create({'name': 'PDC Payable (test)', 'code': 'PDCT02',
                                      'account_type': 'liability_current', 'reconcile': True})
        cls.company.write({'pdc_receivable_account_id': cls.pdc_in.id, 'pdc_payable_account_id': cls.pdc_out.id})
        cls.today = fields.Date.context_today(cls.env['sgc.pdc.cheque'])

    def _invoice(self, move_type='out_invoice', amount=1000.0):
        inv = self.env['account.move'].create({
            'move_type': move_type, 'partner_id': self.partner.id, 'invoice_date': self.today,
            'invoice_line_ids': [(0, 0, {'name': 'Instalment', 'quantity': 1, 'price_unit': amount, 'tax_ids': False})],
        })
        inv.action_post()
        return inv

    def _cheque(self, **kw):
        vals = {'partner_id': self.partner.id, 'bank_name': 'Test Bank', 'amount': 1000.0,
                'cheque_number': 'A%s' % self.env['sgc.pdc.cheque'].search_count([]),
                'cheque_date': self.today + timedelta(days=30), 'journal_id': self.journal.id}
        vals.update(kw)
        if 'pgre_id' in kw:     # only the PGRE import creates mirrors; the record goes back to a normal env
            return self.env['sgc.pdc.cheque'].with_context(sgc_pdc_import=True).create(vals).with_env(self.env)
        return self.env['sgc.pdc.cheque'].create(vals)

    def _run_matchers(self, inv):
        """Both versions of the open-advance matcher (instalment and invoice); the absent one does nothing."""
        self.env['sale.contract.installment'].new({'invoice_id': inv.id})._apply_open_advances()
        inv._apply_open_advances()

    def _holding_balance(self, account):
        lines = self.env['account.move.line'].search([('account_id', '=', account.id), ('parent_state', '=', 'posted')])
        return sum(lines.mapped('balance'))

    def test_received_cheque_holding_to_bank(self):
        inv = self._invoice()
        chq = self._cheque(invoice_id=inv.id)
        chq.action_register()
        self.assertTrue(chq.register_move_id)
        self.assertEqual(chq.payment_id.outstanding_account_id, self.pdc_in)
        self.assertAlmostEqual(self._holding_balance(self.pdc_in), 1000.0)
        self.assertEqual(inv.payment_state, 'not_paid', 'a cheque in hand is not money: the invoice stays open')
        chq.action_deposit()
        chq.action_clear()
        self.assertEqual(chq.state, 'cleared')
        self.assertTrue(chq.clear_move_id)
        self.assertAlmostEqual(self._holding_balance(self.pdc_in), 0.0)
        self.assertIn(inv.payment_state, ('paid', 'in_payment'))
        self.assertEqual(chq.payment_id.state, 'paid')
        self.assertEqual(chq.move_count, 2)

    def test_issued_cheque_holding_to_bank(self):
        bill = self._invoice('in_invoice', 500.0)
        chq = self._cheque(direction='outbound', amount=500.0, invoice_id=bill.id)
        chq.action_register()
        self.assertAlmostEqual(self._holding_balance(self.pdc_out), -500.0)
        chq.action_clear()
        self.assertAlmostEqual(self._holding_balance(self.pdc_out), 0.0)
        self.assertIn(bill.payment_state, ('paid', 'in_payment'))

    # --- general cheques: any party, any role, booked against an account when outside the party ledgers ---
    def _expense(self):
        return self.env['account.account'].create({'name': 'Brokerage (test)', 'code': 'PDCT03', 'account_type': 'expense'})

    def test_issued_cheque_to_broker_against_account(self):
        broker = self.env['res.partner'].create({'name': 'Broker LLC'})
        expense = self._expense()
        chq = self._cheque(direction='outbound', partner_id=broker.id, amount=250000.0,
                           counterpart_account_id=expense.id)
        self.assertEqual(chq.partner_type, 'supplier')
        chq.action_register()
        self.assertEqual(chq.payment_id.destination_account_id, expense)
        self.assertAlmostEqual(self._holding_balance(self.pdc_out), -250000.0)
        chq.action_clear()
        self.assertAlmostEqual(self._holding_balance(self.pdc_out), 0.0)
        self.assertAlmostEqual(self._holding_balance(expense), 250000.0)

    def test_refund_cheque_to_buyer_books_receivable(self):
        chq = self._cheque(direction='outbound', partner_type='customer', amount=300.0)
        chq.action_register()
        self.assertEqual(chq.payment_id.partner_type, 'customer')
        self.assertEqual(chq.payment_id.destination_account_id, self.partner.property_account_receivable_id)

    def test_cheque_from_vendor_books_payable(self):
        chq = self._cheque(partner_type='supplier', amount=120.0)
        self.assertEqual(chq.direction, 'inbound')
        chq.action_register()
        self.assertEqual(chq.payment_id.destination_account_id, self.partner.property_account_payable_id)

    def test_account_without_holding_on_clear(self):
        self.company.pdc_payable_account_id = False
        expense = self._expense()
        chq = self._cheque(direction='outbound', amount=75.0, counterpart_account_id=expense.id)
        chq.action_register()
        chq.action_clear()
        self.assertEqual(chq.payment_id.destination_account_id, expense)
        self.assertAlmostEqual(self._holding_balance(expense), 75.0)

    def test_account_and_invoice_exclusive_and_locked_when_booked(self):
        expense = self._expense()
        with self.assertRaises(ValidationError):
            self._cheque(invoice_id=self._invoice().id, counterpart_account_id=expense.id)
        chq = self._cheque(direction='outbound', counterpart_account_id=expense.id)
        chq.action_register()
        with self.assertRaises(UserError):
            chq.write({'counterpart_account_id': False})
        with self.assertRaises(UserError):
            chq.write({'partner_type': 'customer'})

    def test_refund_cheque_against_credit_note_holding(self):
        refund = self._invoice('out_refund', 300.0)
        chq = self._cheque(direction='outbound', amount=300.0, invoice_id=refund.id)
        self.assertEqual(chq.partner_type, 'customer', 'the credit note decides the ledger, not the direction')
        chq.action_register()
        self.assertEqual(refund.payment_state, 'not_paid')
        chq.action_clear()
        self.assertIn(refund.payment_state, ('paid', 'in_payment'))

    def test_role_must_fit_the_invoice(self):
        inv = self._invoice()
        with self.assertRaises(ValidationError):
            self._cheque(invoice_id=inv.id, partner_type='supplier')
        with self.assertRaises(ValidationError):
            self._cheque(invoice_id=inv.id, direction='outbound', partner_type='customer')
        chq = self._cheque(direction='outbound', amount=50.0)      # booked as a vendor payment
        chq.action_register()
        with self.assertRaises(ValidationError):
            chq.write({'invoice_id': inv.id})                    # would flip the role under a posted payment

    def test_book_against_refuses_money_accounts(self):
        outstanding = (self.journal.outbound_payment_method_line_ids.payment_account_id - self.pdc_out)[:1]
        other = self.env['account.journal'].search([('type', '=', 'bank'), ('company_id', '=', self.company.id),
                                                    ('id', '!=', self.journal.id)], limit=1)             or self.env['account.journal'].create({'name': 'Bank B (test)', 'code': 'PDCB', 'type': 'bank'})
        for acc in (self.pdc_out, self.pdc_in, self.journal.default_account_id, outstanding, other.default_account_id):
            if acc:
                with self.assertRaises(ValidationError, msg=acc.display_name):
                    self._cheque(direction='outbound', counterpart_account_id=acc.id)

    # --- one cheque, several bills ---
    def test_one_cheque_pays_several_bills(self):
        b1, b2 = self._invoice('in_invoice', 300.0), self._invoice('in_invoice', 200.0)
        chq = self._cheque(direction='outbound', amount=500.0, invoice_id=b1.id, extra_invoice_ids=[(6, 0, b2.ids)])
        chq.action_register()
        self.assertEqual((b1 | b2).mapped('payment_state'), ['not_paid', 'not_paid'], 'in hand pays nothing')
        chq.action_clear()
        for bill in b1 | b2:
            self.assertIn(bill.payment_state, ('paid', 'in_payment'))
        self.assertAlmostEqual(self._holding_balance(self.pdc_out), 0.0)
        self.assertEqual(chq.action_open_invoice().get('domain'), [('id', 'in', (b1 | b2).ids)])

    def test_several_bills_without_holding_one_payment(self):
        self.company.pdc_payable_account_id = False
        b1, b2 = self._invoice('in_invoice', 300.0), self._invoice('in_invoice', 200.0)
        chq = self._cheque(direction='outbound', amount=500.0, invoice_id=b1.id, extra_invoice_ids=[(6, 0, b2.ids)])
        chq.action_register()
        chq.action_clear()
        self.assertEqual(len(chq.payment_id), 1)
        for bill in b1 | b2:
            self.assertIn(bill.payment_state, ('paid', 'in_payment'))

    def test_further_bills_same_party_and_type(self):
        b1 = self._invoice('in_invoice', 300.0)
        other = self.env['res.partner'].create({'name': 'Other Vendor'})
        b_other = self.env['account.move'].create({
            'move_type': 'in_invoice', 'partner_id': other.id, 'invoice_date': self.today,
            'invoice_line_ids': [(0, 0, {'name': 'x', 'quantity': 1, 'price_unit': 50.0, 'tax_ids': False})]})
        b_other.action_post()
        with self.assertRaises(ValidationError):
            self._cheque(direction='outbound', invoice_id=b1.id, extra_invoice_ids=[(6, 0, b_other.ids)])
        with self.assertRaises(ValidationError):
            self._cheque(direction='outbound', extra_invoice_ids=[(6, 0, b1.ids)])      # no main bill
        with self.assertRaises(ValidationError):                                         # a customer invoice
            self._cheque(direction='outbound', invoice_id=b1.id, extra_invoice_ids=[(6, 0, self._invoice().ids)])

    def test_further_bills_must_pay_in_one_payment(self):
        Bank = self.env['res.partner.bank']
        bk1 = Bank.create({'partner_id': self.partner.id, 'acc_number': 'AE07 0331 2345 6789 0123 456'})
        bk2 = Bank.create({'partner_id': self.partner.id, 'acc_number': 'AE46 0350 0000 0000 0000 001'})
        b1, b2 = self._invoice('in_invoice', 300.0), self._invoice('in_invoice', 400.0)
        (b1 | b2).button_draft()
        b1.partner_bank_id, b2.partner_bank_id = bk1, bk2
        (b1 | b2).action_post()
        with self.assertRaises(ValidationError):
            self._cheque(direction='outbound', amount=500.0, invoice_id=b1.id, extra_invoice_ids=[(6, 0, b2.ids)])
        eur = self.env.ref('base.EUR')
        eur.active = True
        b3 = self.env['account.move'].create({
            'move_type': 'in_invoice', 'partner_id': self.partner.id, 'invoice_date': self.today,
            'currency_id': eur.id if self.company.currency_id != eur else self.env.ref('base.USD').id,
            'invoice_line_ids': [(0, 0, {'name': 'x', 'quantity': 1, 'price_unit': 100.0, 'tax_ids': False})]})
        b3.currency_id.active = True
        b3.action_post()
        b4 = self._invoice('in_invoice', 100.0)
        with self.assertRaises(ValidationError):
            self._cheque(direction='outbound', amount=200.0, invoice_id=b4.id, extra_invoice_ids=[(6, 0, b3.ids)])

    def test_short_cheque_leaves_rest_open(self):
        self.company.pdc_payable_account_id = False
        b1, b2 = self._invoice('in_invoice', 300.0), self._invoice('in_invoice', 400.0)
        chq = self._cheque(direction='outbound', amount=500.0, invoice_id=b1.id, extra_invoice_ids=[(6, 0, b2.ids)])
        chq.action_register()
        chq.action_clear()
        self.assertEqual(len(chq.payment_id), 1)
        self.assertAlmostEqual(chq.payment_id.amount, 500.0)
        self.assertAlmostEqual(sum((b1 | b2).mapped('amount_residual')), 200.0, msg='no write-off: 200 stays open')

    def test_bounce_reverses_holding_entry(self):
        chq = self._cheque()
        chq.action_register()
        payment, move = chq.payment_id, chq.register_move_id
        chq.action_deposit()
        chq._do_bounce('Insufficient funds')
        self.assertEqual(chq.state, 'bounced')
        self.assertEqual(payment.state, 'rejected')
        self.assertEqual(move.state, 'posted', 'a posted entry is reversed, never deleted')
        self.assertEqual(chq.reverse_move_id.reversed_entry_id, move)
        self.assertEqual(chq.reverse_move_id.date, self.today)
        self.assertAlmostEqual(self._holding_balance(self.pdc_in), 0.0)
        chq.action_reset_draft()
        self.assertFalse(chq.payment_id)
        self.assertFalse(chq.reverse_move_id)

    def test_bounce_after_lock_date_reverses_today(self):
        chq = self._cheque(received_date=self.today - timedelta(days=60))
        chq.action_register()
        self.assertEqual(chq.register_move_id.date, self.today - timedelta(days=60))
        try:
            self.company.sudo().fiscalyear_lock_date = self.today - timedelta(days=30)
        except (UserError, RedirectWarning):
            self.skipTest('this database has unposted entries before the lock date')
        chq._do_bounce('Stopped')
        self.assertEqual(chq.reverse_move_id.date, self.today)
        self.assertAlmostEqual(self._holding_balance(self.pdc_in), 0.0)

    def test_cheque_in_hand_never_settles_an_invoice(self):
        inv = self._invoice()
        chq = self._cheque()
        chq.action_register()
        # automatic matchers (open advances on new instalment invoices) do not see the holding payment
        Payment = self.env['account.payment']
        self.assertIn(chq.payment_id, Payment.search([('id', '=', chq.payment_id.id)]))
        self.assertFalse(Payment.with_context(sgc_pdc_hide_holding=True).search([('id', '=', chq.payment_id.id)]))
        # the invoice "Add" button / manual reconcile is refused
        lines = (inv.line_ids | chq.register_move_id.line_ids).filtered(
            lambda l: l.account_id.account_type == 'asset_receivable' and not l.reconciled)
        with self.assertRaises(UserError):
            lines.reconcile()
        self.assertEqual(inv.payment_state, 'not_paid')
        # the real matcher run by the instalment cron neither fails nor spends the cheque
        self._run_matchers(inv)
        self.assertEqual(inv.payment_state, 'not_paid')
        # the payment-based bank statement (sgc_payment_statement_reconcile) does not book it as bank money
        if 'sgc_payment_statement_reconcile' in self.env['ir.module.module']._installed():
            self.assertFalse(self.journal._unmatched_payment_lines(self.today) & chq.register_move_id.line_ids)
        # an ordinary receipt is still offered to the invoice
        receipt = self.env['account.payment'].create({
            'payment_type': 'inbound', 'partner_type': 'customer', 'partner_id': self.partner.id,
            'amount': 400.0, 'journal_id': self.journal.id})
        receipt.action_post()
        self._run_matchers(inv)
        self.assertAlmostEqual(inv.amount_residual, 600.0)

    def test_create_and_booked_cheque_locks(self):
        Cheque = self.env['sgc.pdc.cheque']
        base = {'partner_id': self.partner.id, 'cheque_number': 'L1', 'amount': 10.0,
                'cheque_date': self.today, 'journal_id': self.journal.id}
        with self.assertRaises(UserError):
            Cheque.create(dict(base, state='cleared'))
        with self.assertRaises(UserError):
            Cheque.create(dict(base, pgre_id=999003))
        chq = self._cheque()
        chq.write({'amount': 900.0})                  # draft: free to correct
        chq.action_register()
        with self.assertRaises(UserError):
            chq.write({'amount': 800.0})              # booked: the holding entry says 900
        # alerts re-arm only when the date really changes
        chq._wf().write({'upcoming_notified': True})
        chq.write({'cheque_date': chq.cheque_date})
        self.assertTrue(chq.upcoming_notified)
        chq.write({'cheque_date': chq.cheque_date + timedelta(days=1)})
        self.assertFalse(chq.upcoming_notified)

    def test_status_changes_only_through_buttons(self):
        chq = self._cheque()
        with self.assertRaises(UserError):
            chq.write({'state': 'cleared'})
        mirror = self._cheque(pgre_id=999002)
        with self.assertRaises(UserError):
            mirror.write({'amount': 5.0})
        mirror.write({'notes': 'Finance note'})       # free text stays editable
        mirror.with_context(sgc_pdc_import=True).write({'amount': 5.0})
        self.assertEqual(mirror.amount, 5.0)

    def test_holding_account_must_reconcile(self):
        self.pdc_in.reconcile = False
        with self.assertRaises(UserError):
            self._cheque().action_register()

    def test_without_holding_account_payment_on_clear(self):
        self.company.pdc_receivable_account_id = False
        chq = self._cheque()
        chq.action_register()
        self.assertFalse(chq.payment_id)
        chq.action_clear()
        self.assertTrue(chq.payment_id)

    def test_mirrored_cheque_is_monitor_only(self):
        chq = self._cheque(pgre_id=999001)
        self.assertTrue(chq.is_mirror)
        with self.assertRaises(UserError):
            chq.action_register()

    def test_batch_and_deposit_slip(self):
        batch = self.env['sgc.pdc.batch'].create({'partner_id': self.partner.id, 'journal_id': self.journal.id})
        cheques = self._cheque(batch_id=batch.id) | self._cheque(batch_id=batch.id, amount=250.0)
        self.assertEqual(batch.state, 'draft')
        self.assertAlmostEqual(batch.total_amount, 1250.0)
        batch.action_register_all()
        self.assertEqual(batch.state, 'open')
        action = self.env['sgc.pdc.deposit']._create_from_cheques(cheques)
        slip = self.env['sgc.pdc.deposit'].browse(action['res_id'])
        self.assertEqual(slip.cheque_count, 2)
        slip.action_confirm()
        self.assertEqual(set(cheques.mapped('state')), {'deposited'})
        slip.action_clear_all()
        self.assertEqual(batch.state, 'done')
        self.assertAlmostEqual(batch.cleared_amount, 1250.0)

    def test_cancel_deposit_slip_puts_cheques_back_in_hand(self):
        chq = self._cheque()
        chq.action_register()
        slip = self.env['sgc.pdc.deposit'].create({'journal_id': self.journal.id, 'cheque_ids': [(6, 0, chq.ids)]})
        slip.action_confirm()
        slip.action_cancel()
        self.assertEqual(chq.state, 'registered')
        self.assertFalse(chq.deposit_id)

    def test_cheque_numbers_run_on(self):
        self.assertEqual(cheque_numbers('000098', 3), ['000098', '000099', '000100'])
        self.assertEqual(cheque_numbers('CHQ-9', 2), ['CHQ-9', 'CHQ-10'])
        with self.assertRaises(UserError):
            cheque_numbers('ABC', 1)

    def test_generate_one_cheque_per_instalment(self):
        open_inst = self.env['sale.contract.installment'].search(
            [('state', 'not in', ('paid', 'cancelled')), ('due_date', '!=', False),
             ('contract_id.buyer_id', '!=', False), ('amount', '>', 0)], limit=1)
        if not open_inst:
            self.skipTest('no open instalment in this database')
        self.company.pdc_receivable_account_id = False     # create only, no posting on real data
        contract = open_inst.contract_id
        wiz = self.env['sgc.pdc.generate.wizard'].with_context(default_contract_id=contract.id).new(
            {'first_cheque_number': '700001', 'bank_name': 'Test Bank', 'register_now': False})
        wiz._onchange_contract_id()
        wiz = self.env['sgc.pdc.generate.wizard'].create({
            'contract_id': contract.id, 'first_cheque_number': '700001', 'bank_name': 'Test Bank',
            'register_now': False, 'installment_ids': [(6, 0, wiz.installment_ids.ids)]})
        batch = self.env['sgc.pdc.batch'].browse(wiz.action_generate()['res_id'])
        cheques = batch.cheque_ids
        self.assertTrue(cheques)
        self.assertEqual(cheques.installment_id, wiz.installment_ids.filtered(lambda i: wiz._amount(i) > 0))
        ordered = cheques.sorted(lambda c: (c.cheque_date, c.installment_id.sequence, c.installment_id.id))
        self.assertEqual(ordered.mapped('cheque_number'), cheque_numbers('700001', len(cheques)),
                         'numbers run on with no gap for skipped instalments')
        self.assertEqual(set(cheques.mapped('partner_id')), {contract.buyer_id})
        self.assertEqual(batch.sale_contract_id, contract)
        self.assertEqual(batch.company_id, self.env['sgc.pdc.cheque']._receivable_company(cheques.installment_id[:1]))
        # the screen domain is not trusted: a second run, or a foreign instalment, is refused
        with self.assertRaises(UserError):
            self.env['sgc.pdc.generate.wizard'].create({
                'contract_id': contract.id, 'first_cheque_number': '800001',
                'installment_ids': [(6, 0, cheques.installment_id.ids)]}).action_generate()
        other = self.env['sale.contract.installment'].search(
            [('contract_id', '!=', contract.id), ('state', 'not in', ('paid', 'cancelled')), ('due_date', '!=', False),
             ('amount', '>', 0)], limit=1)
        if other:
            with self.assertRaises(UserError):
                self.env['sgc.pdc.generate.wizard'].create({
                    'contract_id': contract.id, 'first_cheque_number': '900001',
                    'installment_ids': [(6, 0, other.ids)]}).action_generate()

    def test_receipts_zip_one_file_per_record(self):
        cheques = self._cheque() | self._cheque()
        cheques.action_register()
        data = receipts_zip(self.env, 'sgc.pdc.cheque', cheques.ids)
        names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        self.assertEqual(len(names), 2)
        self.assertEqual(len(set(names)), 2)

    def test_email_receipts_only_to_registered_email(self):
        no_mail = self.env['res.partner'].create({'name': 'No Email'})
        draft = self._cheque()
        cheques = self._cheque() | self._cheque(partner_id=no_mail.id)
        cheques.action_register()
        res = (cheques | draft).action_email_receipts()     # the draft gets no receipt
        self.assertIn('1 receipt', res['params']['message'])
        mails = self.env['mail.mail'].search([('model', '=', 'sgc.pdc.cheque'), ('res_id', 'in', cheques.ids)])
        self.assertEqual(mails.recipient_ids, self.partner)

    def test_cheque_leaf_prints_for_issued_only(self):
        out = self._cheque(direction='outbound')
        self.assertEqual(out.action_print_cheque()['report_name'], 'sgc_pdc_management.report_pdc_cheque_print')
        with self.assertRaises(UserError):
            self._cheque().action_print_cheque()
        html = self.env['ir.actions.report']._render_qweb_html(
            'sgc_pdc_management.action_report_pdc_cheque_print', out.ids)[0]
        self.assertIn(b'A/C PAYEE ONLY', html)

    def test_accounting_user_sees_and_works_the_register(self):
        user = new_test_user(self.env, login='pdc_acc', groups='account.group_account_invoice')
        self.assertTrue(user.has_group('sgc_pdc_management.group_pdc_user'))
        manager = new_test_user(self.env, login='pdc_adv', groups='account.group_account_manager')
        self.assertTrue(manager.has_group('sgc_pdc_management.group_pdc_manager'))
        # register without posting: posting rights are the accounting module's business, not the register's
        self.company.pdc_receivable_account_id = False
        chq = self._cheque().with_user(user)
        chq.action_register()
        self.assertEqual(chq.state, 'registered')
        menu = self.env.ref('sgc_pdc_management.menu_sgc_pdc_root')
        self.assertIn(menu.id, self.env['ir.ui.menu'].with_user(user)._visible_menu_ids())

    def test_reports_render(self):
        chq = self._cheque()
        batch = self.env['sgc.pdc.batch'].create({'partner_id': self.partner.id, 'cheque_ids': [(4, chq.id)]})
        slip = self.env['sgc.pdc.deposit'].create({'journal_id': self.journal.id})
        R = self.env['ir.actions.report']
        for ref, ids in (('sgc_pdc_management.action_report_pdc_batch', batch.ids),
                         ('sgc_pdc_management.action_report_pdc_deposit', slip.ids),
                         ('sgc_pdc_management.action_report_pdc_receipt', chq.ids)):
            self.assertTrue(R._render_qweb_html(ref, ids)[0])
