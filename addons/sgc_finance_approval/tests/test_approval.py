from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestFinanceApproval(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.sgc_short_code = 'TST'
        accounting = cls.env.ref('account.group_account_manager')

        def user(login, *groups):
            return cls.env['res.users'].with_context(no_reset_password=True).create({
                'name': login, 'login': login, 'company_id': cls.company.id, 'company_ids': [(6, 0, cls.company.ids)],
                'group_ids': [(6, 0, [cls.env.ref('base.group_user').id, accounting.id]
                                      + [cls.env.ref('sgc_finance_approval.' + g).id for g in groups])]})

        cls.clerk = user('fa_clerk')
        cls.reviewer = user('fa_reviewer', 'group_reviewer')
        cls.approver = user('fa_approver', 'group_approver')
        cls.cfo = user('fa_cfo', 'group_cfo')
        cls.partner = cls.env['res.partner'].create({'name': 'FA Customer'})
        cls.env['ir.config_parameter'].sudo().set_param('sgc_finance_approval.cfo_threshold', '100000')
        cls.env['ir.config_parameter'].sudo().set_param('sgc_finance_approval.enabled', 'True')

    def _invoice(self, amount, user=None):
        return self.env['account.move'].with_user(user or self.clerk).create({
            'move_type': 'out_invoice', 'partner_id': self.partner.id, 'company_id': self.company.id,
            'invoice_date': fields.Date.today(),
            'invoice_line_ids': [(0, 0, {'name': 'Service', 'quantity': 1, 'price_unit': amount,
                                         'tax_ids': [(6, 0, [])]})],
        })

    def test_held_reviewed_approved(self):
        move = self._invoice(5000)
        move.action_post()
        self.assertEqual((move.state, move.sgc_approval_state), ('draft', 'to_review'))
        with self.assertRaises(UserError):  # registered it: cannot review it
            move.with_user(self.clerk).action_sgc_review()
        with self.assertRaises(UserError):  # not a reviewer
            move.with_user(self.approver).action_sgc_review()
        move.with_user(self.reviewer).action_sgc_review()
        with self.assertRaises(UserError):  # reviewed it: cannot approve it
            move.with_user(self.reviewer).action_sgc_approve()
        move.with_user(self.approver).action_sgc_approve()
        self.assertEqual((move.state, move.sgc_approval_state), ('posted', 'approved'))
        self.assertTrue(move.sgc_company_ref.startswith('TST-'))

    def test_cfo_above_threshold(self):
        move = self._invoice(150000)
        move.action_post()
        move.with_user(self.reviewer).action_sgc_review()
        self.assertTrue(move.sgc_needs_cfo)
        with self.assertRaises(UserError):
            move.with_user(self.approver).action_sgc_approve()
        move.with_user(self.cfo).action_sgc_approve()
        self.assertEqual(move.state, 'posted')

    def test_own_record_never_approved(self):
        move = self._invoice(5000, user=self.approver)
        move.with_user(self.approver).action_post()
        move.with_user(self.reviewer).action_sgc_review()
        with self.assertRaises(UserError):
            move.with_user(self.approver).action_sgc_approve()

    def test_return_resets(self):
        move = self._invoice(5000)
        move.action_post()
        move.with_user(self.reviewer).action_sgc_return()
        self.assertEqual(move.sgc_approval_state, 'draft')

    def test_synced_and_skip_post_directly(self):
        synced = self._invoice(5000)
        self.env['pgre.sync.binding'].sudo().create({'model': 'account.move', 'pgre_id': 987654321, 'vps_id': synced.id})
        synced.action_post()
        self.assertEqual((synced.state, synced.sgc_approval_state), ('posted', 'exempt'))
        skipped = self._invoice(5000)
        skipped.with_context(sgc_finance_approval_skip=True).action_post()
        self.assertEqual(skipped.state, 'posted')

    def test_manual_payment_held(self):
        journal = self.env['account.journal'].search(
            [('type', '=', 'bank'), ('company_id', '=', self.company.id)], limit=1)
        payment = self.env['account.payment'].with_user(self.clerk).create({
            'payment_type': 'inbound', 'partner_type': 'customer', 'partner_id': self.partner.id,
            'amount': 250000, 'journal_id': journal.id})
        payment.action_post()
        self.assertEqual((payment.state, payment.sgc_approval_state), ('draft', 'to_review'))
        self.assertFalse(payment.move_id.filtered(lambda m: m.state == 'posted'))
        payment.with_user(self.reviewer).action_sgc_review()
        with self.assertRaises(UserError):
            payment.with_user(self.approver).action_sgc_approve()
        payment.with_user(self.cfo).action_sgc_approve()
        self.assertNotEqual(payment.state, 'draft')
        self.assertEqual(payment.move_id.state, 'posted')

    def test_switched_off_posts(self):
        self.env['ir.config_parameter'].sudo().set_param('sgc_finance_approval.enabled', 'False')
        move = self._invoice(5000)
        move.action_post()
        self.assertEqual((move.state, move.sgc_approval_state), ('posted', 'exempt'))

    def test_journal_entries_not_held(self):
        move = self.env['account.move'].create({'move_type': 'entry', 'line_ids': []})
        self.assertFalse(move._sgc_held())

    def test_register_payment_then_approval_reconciles(self):
        invoice = self._invoice(5000)
        invoice.with_context(sgc_finance_approval_skip=True).action_post()
        wizard = self.env['account.payment.register'].with_user(self.clerk).with_context(
            active_model='account.move', active_ids=invoice.ids).create({})
        wizard._create_payments()
        payment = invoice.matched_payment_ids
        self.assertEqual((payment.state, payment.sgc_approval_state), ('draft', 'to_review'))
        self.assertNotIn(invoice.payment_state, ('paid', 'in_payment'))
        payment.with_user(self.reviewer).action_sgc_review()
        payment.with_user(self.approver).action_sgc_approve()
        self.assertNotEqual(payment.state, 'draft')
        self.assertIn(invoice.payment_state, ('paid', 'in_payment'))

    def test_admin_approves_above_threshold(self):
        admin = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'fa_admin', 'login': 'fa_admin', 'company_id': self.company.id,
            'company_ids': [(6, 0, self.company.ids)],
            'group_ids': [(6, 0, [self.env.ref('base.group_system').id])]})
        move = self._invoice(150000)
        move.action_post()
        move.with_user(self.reviewer).action_sgc_review()
        move.with_user(admin).action_sgc_approve()
        self.assertEqual((move.state, move.sgc_approved_by_id), ('posted', admin))

    def test_signoff_printed(self):
        self.reviewer.sgc_signature = (
            'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==')
        move = self._invoice(5000)
        move.with_user(self.clerk).action_post()
        self.assertTrue(move.sgc_submitted_on)
        move.with_user(self.reviewer).action_sgc_review()
        move.with_user(self.approver).action_sgc_approve()
        rows = move._sgc_signoff()
        self.assertEqual([r['user'] for r in rows], [self.clerk, self.reviewer, self.approver])
        self.assertTrue(all(r['date'] for r in rows))
        html = self.env['ir.actions.report']._render_qweb_html('account.report_invoice', move.ids)[0].decode().lower()
        for text in ('Prepared by', 'Reviewed by', 'Approved by', 'fa_clerk', 'fa_reviewer', 'fa_approver',
                     'data:image/png;base64', rows[2]['date']):
            self.assertIn(text.lower(), html)

    def test_voucher_signoff(self):
        journal = self.env['account.journal'].search(
            [('type', '=', 'bank'), ('company_id', '=', self.company.id)], limit=1)
        payment = self.env['account.payment'].with_user(self.clerk).create({
            'payment_type': 'outbound', 'partner_type': 'supplier', 'partner_id': self.partner.id,
            'amount': 500, 'journal_id': journal.id})
        payment.action_post()
        payment.with_user(self.reviewer).action_sgc_review()
        payment.with_user(self.approver).action_sgc_approve()
        html = self.env['ir.actions.report']._render_qweb_html('account.action_report_payment_receipt', payment.ids)[0].decode().lower()
        for text in ('Reviewed by', 'fa_reviewer', 'fa_approver', 'Received by (payee)'):
            self.assertIn(text.lower(), html)

    def test_incomplete_refused_at_confirm(self):
        """ Odoo's completeness checks run at Confirm: nothing incomplete reaches the reviewer. """
        empty = self.env['account.move'].with_user(self.clerk).create({
            'move_type': 'out_invoice', 'partner_id': self.partner.id, 'company_id': self.company.id})
        with self.assertRaises(UserError):
            empty.action_post()
        self.assertEqual(empty.sgc_approval_state, 'draft')
        bill = self.env['account.move'].with_user(self.clerk).create({
            'move_type': 'in_invoice', 'partner_id': self.partner.id, 'company_id': self.company.id,
            'invoice_line_ids': [(0, 0, {'name': 'Fee', 'quantity': 1, 'price_unit': 500, 'tax_ids': [(6, 0, [])]})]})
        with self.assertRaises(UserError):  # no bill date
            bill.action_post()
        self.assertEqual(bill.sgc_approval_state, 'draft')
        bill.invoice_date = fields.Date.today()
        bill.action_post()
        self.assertEqual(bill.sgc_approval_state, 'to_review')
