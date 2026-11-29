# -*- coding: utf-8 -*-
from datetime import date

from odoo.tests.common import TransactionCase, tagged
from odoo.exceptions import UserError


@tagged('post_install', '-at_install')
class TestIntercompanyPhase0(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))

        cls.company68 = cls.env['res.company'].browse(68)
        cls.company1 = cls.env['res.company'].browse(1)
        cls.partner1 = cls.env['res.partner'].browse(1)
        cls.partner1636 = cls.env['res.partner'].browse(1636)

        # These accounts are the ones actually used by the 68 <-> 1 activity.
        cls.acc_receivable = cls.env['account.account'].browse(2128)
        cls.acc_payable = cls.env['account.account'].browse(3642)
        cls.acc_revenue = cls.env['account.account'].browse(2219)
        cls.acc_expense = cls.env['account.account'].browse(814)

        cls.sale_tax = cls.env['account.tax'].search([
            ('type_tax_use', '=', 'sale'), ('amount', '=', 5.0),
            ('company_id', '=', cls.company68.id),
        ], limit=1)
        cls.purchase_tax = cls.env['account.tax'].search([
            ('type_tax_use', '=', 'purchase'), ('amount', '=', 5.0),
            ('company_id', '=', cls.company1.id),
        ], limit=1)

        cls.sale_journal_68 = cls.env['account.journal'].search([
            ('company_id', '=', cls.company68.id), ('type', '=', 'sale'),
        ], limit=1)
        cls.purchase_journal_68 = cls.env['account.journal'].search([
            ('company_id', '=', cls.company68.id), ('type', '=', 'purchase'),
        ], limit=1)
        cls.sale_journal_1 = cls.env['account.journal'].search([
            ('company_id', '=', cls.company1.id), ('type', '=', 'sale'),
        ], limit=1)
        cls.purchase_journal_1 = cls.env['account.journal'].search([
            ('company_id', '=', cls.company1.id), ('type', '=', 'purchase'),
        ], limit=1)
        cls.bank_journal_68 = cls.env['account.journal'].search([
            ('company_id', '=', cls.company68.id), ('type', '=', 'bank'),
        ], limit=1)
        cls.bank_journal_1 = cls.env['account.journal'].search([
            ('company_id', '=', cls.company1.id), ('type', '=', 'bank'),
        ], limit=1)

        cls.product = cls.env['product.product'].create({
            'name': 'IC Commission Test',
            'type': 'service',
            'sale_ok': True,
            'purchase_ok': True,
        })

        cls.group = cls.env['intercompany.group'].create({
            'name': 'Park Group IC Proof',
            'code': 'PGIC-PROOF',
            'parent_company_id': cls.company68.id,
            'currency_id': cls.company68.currency_id.id,
            'member_ids': [
                (0, 0, {
                    'company_id': cls.company68.id,
                    'partner_id': cls.partner1636.id,
                    'role': 'parent',
                    'ownership_pct': 100.0,
                    'receivable_account_id': cls.acc_receivable.id,
                    'payable_account_id': cls.acc_payable.id,
                    'sales_journal_id': cls.sale_journal_68.id,
                    'purchase_journal_id': cls.purchase_journal_68.id,
                }),
                (0, 0, {
                    'company_id': cls.company1.id,
                    'partner_id': cls.partner1.id,
                    'role': 'subsidiary',
                    'ownership_pct': 100.0,
                    'receivable_account_id': cls.acc_payable.id,
                    'payable_account_id': cls.acc_payable.id,
                    'sales_journal_id': cls.sale_journal_1.id,
                    'purchase_journal_id': cls.purchase_journal_1.id,
                }),
            ],
        })

        cls.transaction_type = cls.env['intercompany.transaction.type'].create({
            'code': 'IC-PROOF',
            'name': 'IC Proof Invoice',
            'document_type': 'out_invoice',
            'origin_account_id': cls.acc_revenue.id,
            'counterpart_account_id': cls.acc_expense.id,
            'tax_id': cls.sale_tax.id,
            'counterpart_tax_id': cls.purchase_tax.id,
        })

        cls.manager = cls.env['res.users'].create({
            'name': 'IC Manager',
            'login': 'ic_manager_test',
            'email': 'ic_manager_test@example.com',
            'group_ids': [(6, 0, [
                cls.env.ref('sgc_intercompany.group_intercompany_manager').id,
                cls.env.ref('account.group_account_manager').id,
                cls.env.ref('purchase.group_purchase_user').id,
            ])],
            'company_ids': [(6, 0, [cls.company1.id, cls.company68.id])],
            'company_id': cls.company1.id,
        })

    def setUp(self):
        super().setUp()
        self.group.write({'approval_limit': 0.0})

    def _setup_destination(self):
        destination = self.env['res.company'].create({
            'name': 'IC Consolidation Proof',
            'currency_id': self.company68.currency_id.id,
        })
        journal = self.env['account.journal'].create({
            'name': 'IC Consolidation Journal',
            'code': 'ICCONS',
            'type': 'general',
            'company_id': destination.id,
        })
        accounts = self.env['account.account'].browse([
            self.acc_receivable.id, self.acc_payable.id,
        ])
        accounts.with_context(defer_account_code_checks=True).write({
            'company_ids': [(4, destination.id)],
        })
        self.group.write({
            'consolidation_company_id': destination.id,
            'elimination_journal_id': journal.id,
        })
        return destination, journal

    def _create_counterpart_document(self, amount, doc_date):
        return self.env['intercompany.document'].create({
            'group_id': self.group.id,
            'company_id': self.company1.id,
            'counterpart_company_id': self.company68.id,
            'origin_partner_id': self.partner1636.id,
            'counterpart_partner_id': self.partner1.id,
            'transaction_type_id': self.transaction_type.id,
            'date': doc_date,
            'amount_total': amount,
            'product_id': self.product.id,
            'quantity': 1.0,
            'price_unit': amount,
            'agreement_state': 'counterpart_draft',
        })

    def _create_document(self, amount=100000.0, doc_date=None):
        return self.env['intercompany.document'].create({
            'group_id': self.group.id,
            'company_id': self.company68.id,
            'counterpart_company_id': self.company1.id,
            'origin_partner_id': self.partner1.id,
            'counterpart_partner_id': self.partner1636.id,
            'transaction_type_id': self.transaction_type.id,
            'date': doc_date or date(2026, 11, 1),
            'amount_total': amount,
            'product_id': self.product.id,
            'quantity': 1.0,
            'price_unit': amount,
        })

    def _post_mirror(self, doc):
        doc.action_post_origin()
        doc.action_post_counterpart()

    def test_00_document_keyed_in_from_the_form(self):
        """The form shows the untaxed amount, not price_unit: both sides must still carry it."""
        doc = self._create_document()
        doc.write({'price_unit': 0.0, 'amount_untaxed': 50000.0, 'amount_total': 52500.0})
        self._post_mirror(doc)
        self.assertEqual(doc.origin_move_id.amount_untaxed, 50000.0)
        self.assertEqual(doc.counterpart_move_id.amount_untaxed, 50000.0)

    def test_01_unpaid_mirror_and_partial_settlement(self):
        """A confirmed unpaid mirror stays open; a partial payment clears only locally."""
        doc = self._create_document()
        self._post_mirror(doc)

        self.assertEqual(doc.origin_move_id.state, 'posted')
        self.assertEqual(doc.counterpart_move_id.state, 'posted')
        self.assertEqual(doc.agreement_state, 'confirmed')
        self.assertEqual(doc.origin_settlement_state, 'open')
        self.assertEqual(doc.counterpart_settlement_state, 'open')
        self.assertEqual(doc.amount_total, 105000.0)

        # Counterpart company pays part of the bill.
        doc.action_register_counterpart_payment(40000.0)
        self.assertEqual(doc.counterpart_settlement_state, 'partially_settled')

        # Origin company records the matching receipt.
        doc.action_register_origin_receipt(40000.0)
        self.assertEqual(doc.origin_settlement_state, 'partially_settled')

        origin_settlement = doc.settlement_ids.filtered(
            lambda s: s.side == 'origin'
        )
        counterpart_settlement = doc.settlement_ids.filtered(
            lambda s: s.side == 'counterpart'
        )
        self.assertEqual(origin_settlement.residual_amount, 65000.0)
        self.assertEqual(counterpart_settlement.residual_amount, 65000.0)

        print('\n[PHASE0-1] mirror confirmed; origin residual=%s counterpart residual=%s' % (
            origin_settlement.residual_amount,
            counterpart_settlement.residual_amount,
        ))

    def test_02_loan_drawdown_and_repayment(self):
        """A loan agreement records drawdown and repayment in both ledgers."""
        loan = self.env['intercompany.loan.agreement'].create({
            'name': 'IC Proof Loan',
            'group_id': self.group.id,
            'lender_company_id': self.company68.id,
            'borrower_company_id': self.company1.id,
            'currency_id': self.company68.currency_id.id,
            'principal': 50000.0,
            'start_date': date(2026, 11, 1),
            'end_date': date(2027, 11, 1),
            'lender_account_id': self.acc_receivable.id,
            'borrower_account_id': self.acc_payable.id,
            'lender_bank_journal_id': self.bank_journal_68.id,
            'borrower_bank_journal_id': self.bank_journal_1.id,
        })
        drawdown = loan.action_disburse()
        self.assertEqual(drawdown.event_type, 'drawdown')
        self.assertEqual(drawdown.state, 'posted')
        self.assertEqual(drawdown.lender_move_id.state, 'posted')
        self.assertEqual(drawdown.borrower_move_id.state, 'posted')

        repayment = loan.action_repay(20000.0, date(2026, 12, 1))
        self.assertEqual(repayment.event_type, 'repayment')
        self.assertEqual(repayment.amount, 20000.0)

        print('\n[PHASE0-2] loan drawdown=%s repayment=%s' % (
            drawdown.amount, repayment.amount,
        ))

    def test_03_cross_period_cash_transfer(self):
        """A cash transfer dated across periods leaves cash in transit."""
        cit = self.env['account.account'].create({
            'name': 'IC Cash in Transit Proof',
            'code': '999998',
            'account_type': 'asset_current',
            'reconcile': True,
        })
        cit.with_context(defer_account_code_checks=True).write({
            'company_ids': [(4, self.company68.id)],
        })
        cit.with_company(self.company68).sudo().write({'code': '999998'})
        transfer = self.env['intercompany.cash_transfer'].create({
            'group_id': self.group.id,
            'sender_company_id': self.company68.id,
            'receiver_company_id': self.company1.id,
            'purpose': 'standalone_funding',
            'amount': 25000.0,
            'sender_date': date(2026, 11, 1),
            'receiver_date': date(2026, 12, 1),
            'sender_bank_journal_id': self.bank_journal_68.id,
            'receiver_bank_journal_id': self.bank_journal_1.id,
            'cash_in_transit_account_id': cit.id,
        })
        self.assertEqual(transfer.cash_in_transit_balance, 25000.0)
        transfer.action_post()
        self.assertEqual(transfer.state, 'posted')
        self.assertEqual(transfer.sender_move_id.state, 'posted')
        self.assertEqual(transfer.receiver_move_id.state, 'posted')

        print('\n[PHASE0-3] cash transfer posted; in-transit=%s' % (
            transfer.cash_in_transit_balance,
        ))

    def test_04_elimination_through_destination(self):
        """A close run previews, approves, and posts a balanced elimination."""
        doc = self._create_document(amount=100000.0, doc_date=date(2026, 11, 2))
        self._post_mirror(doc)

        destination = self.env['res.company'].create({
            'name': 'IC Consolidation Proof',
            'currency_id': self.company68.currency_id.id,
        })
        journal = self.env['account.journal'].create({
            'name': 'IC Consolidation Journal',
            'code': 'ICCONS',
            'type': 'general',
            'company_id': destination.id,
        })

        # Make the existing accounts available in the destination company.
        accounts = self.env['account.account'].browse([
            self.acc_receivable.id, self.acc_payable.id,
        ])
        accounts.with_context(defer_account_code_checks=True).write({
            'company_ids': [(4, destination.id)],
        })

        self.group.write({
            'consolidation_company_id': destination.id,
            'elimination_journal_id': journal.id,
        })

        close = self.env['intercompany.close.run'].create({
            'group_id': self.group.id,
            'period_from': date(2026, 9, 1),
            'period_to': date(2026, 11, 30),
        })
        close.action_preview()
        self.assertEqual(close.state, 'previewed')
        self.assertEqual(close.total_debit, close.total_credit)
        self.assertEqual(close.difference, 0.0)

        close.action_approve()
        self.assertEqual(close.state, 'approved')

        close.action_post()
        self.assertEqual(close.state, 'posted')
        self.assertEqual(close.destination_move_id.state, 'posted')
        self.assertEqual(doc.group_close_state, 'posted')

        print('\n[PHASE0-4] elimination posted: debit=%s credit=%s move=%s' % (
            close.total_debit, close.total_credit, close.destination_move_id.name,
        ))

    def test_05_approval_workflow(self):
        """A document above the approval limit needs a different manager's approval."""
        self.group.write({'approval_limit': 50000.0})
        doc = self._create_document(amount=100000.0)
        self.assertTrue(doc.approval_required)
        doc.action_request_approval()
        self.assertEqual(doc.approval_state, 'pending')
        with self.assertRaises(UserError):
            doc.action_approve()
        doc.with_env(self.env(user=self.manager.id)).action_approve()
        self.assertEqual(doc.approval_state, 'approved')
        doc.with_env(self.env(user=self.manager.id)).action_post_origin()
        self.assertEqual(doc.origin_move_id.state, 'posted')
        print('\n[PHASE1-5] approval workflow passed')

    def test_06_maker_checker(self):
        """The requester cannot approve their own document."""
        self.group.write({'approval_limit': 50000.0})
        doc = self._create_document(amount=100000.0)
        doc.action_request_approval()
        with self.assertRaises(UserError):
            doc.action_approve()
        print('\n[PHASE1-6] maker cannot approve own document')

    def test_07_approval_invalidation(self):
        """Changing a controlled field invalidates an approved document."""
        self.group.write({'approval_limit': 50000.0})
        doc = self._create_document(amount=100000.0)
        doc.action_request_approval()
        doc.with_env(self.env(user=self.manager.id)).action_approve()
        self.assertEqual(doc.approval_state, 'approved')
        doc.write({'amount_total': 200000.0})
        self.assertNotEqual(doc.approval_state, 'approved')
        print('\n[PHASE1-7] approval invalidated after controlled field change')

    def test_08_tax_matrix(self):
        """The tax matrix supplies origin and counterpart taxes."""
        self.env['intercompany.tax.matrix'].create({
            'group_id': self.group.id,
            'company_id': self.company68.id,
            'transaction_type_id': self.transaction_type.id,
            'origin_tax_id': self.sale_tax.id,
            'counterpart_tax_id': self.purchase_tax.id,
            'effective_from': date(2026, 1, 1),
        })
        doc = self._create_document()
        self.assertEqual(doc._tax_for(self.company68), self.sale_tax)
        self.assertEqual(
            doc._tax_for(self.company68, counterpart=True),
            self.purchase_tax,
        )
        print('\n[PHASE1-8] tax matrix lookup passed')

    def test_09_close_run_double_post(self):
        """A posted close run cannot be posted again."""
        self._setup_destination()
        doc = self._create_document(amount=100000.0, doc_date=date(2026, 11, 3))
        self._post_mirror(doc)
        close = self.env['intercompany.close.run'].create({
            'group_id': self.group.id,
            'period_from': date(2026, 9, 1),
            'period_to': date(2026, 11, 30),
        })
        close.action_preview()
        close.action_approve()
        close.action_post()
        with self.assertRaises(UserError):
            close.action_post()
        print('\n[PHASE1-9] double-post blocked')

    def test_10_close_run_reversal(self):
        """Reopening a posted close run posts a reversal, not an edit."""
        self._setup_destination()
        doc = self._create_document(amount=100000.0, doc_date=date(2026, 11, 4))
        self._post_mirror(doc)
        close = self.env['intercompany.close.run'].create({
            'group_id': self.group.id,
            'period_from': date(2026, 9, 1),
            'period_to': date(2026, 11, 30),
        })
        close.action_preview()
        close.action_approve()
        close.action_post()
        close.action_reopen()
        self.assertEqual(close.state, 'approved')
        self.assertEqual(close.reversal_move_id.state, 'posted')
        print('\n[PHASE1-10] reversal posted on reopen')

    def test_11_matching_amount_date(self):
        """A unique amount+date candidate is proposed and can be confirmed."""
        self.env['intercompany.matching.rule'].create({
            'group_id': self.group.id,
            'name': 'Amount + Date',
            'match_by': 'amount_date',
            'amount_tolerance': 1.0,
            'date_tolerance_days': 5,
            'priority': 10,
        })
        origin = self._create_document(
            amount=50000.0, doc_date=date(2026, 11, 10),
        )
        counterpart = self._create_counterpart_document(
            50000.0, date(2026, 11, 10),
        )
        run = self.env['intercompany.match.run'].create({
            'group_id': self.group.id,
            'date_from': date(2026, 11, 1),
            'date_to': date(2026, 11, 30),
        })
        run.action_run()
        match = self.env['intercompany.match'].search([
            ('document_id', '=', origin.id),
            ('counterpart_document_id', '=', counterpart.id),
        ], limit=1)
        self.assertTrue(match)
        self.assertEqual(match.state, 'proposed')
        match.action_confirm()
        self.assertEqual(origin.agreement_state, 'confirmed')
        self.assertEqual(counterpart.agreement_state, 'confirmed')
        print('\n[PHASE2-11] amount+date match proposed and confirmed')

    def test_12_matching_ambiguous(self):
        """Multiple candidates raise an exception instead of a match."""
        self.env['intercompany.matching.rule'].create({
            'group_id': self.group.id,
            'name': 'Amount + Date',
            'match_by': 'amount_date',
            'amount_tolerance': 1.0,
            'date_tolerance_days': 5,
            'priority': 10,
        })
        origin = self._create_document(
            amount=50000.0, doc_date=date(2026, 11, 11),
        )
        for _index in range(2):
            self._create_counterpart_document(
                50000.0, date(2026, 11, 11),
            )
        run = self.env['intercompany.match.run'].create({
            'group_id': self.group.id,
            'date_from': date(2026, 11, 1),
            'date_to': date(2026, 11, 30),
        })
        run.action_run()
        exceptions = self.env['intercompany.exception'].search([
            ('document_id', '=', origin.id),
            ('type', '=', 'ambiguous_candidate'),
        ])
        self.assertTrue(exceptions)
        print('\n[PHASE2-12] ambiguous candidates routed to exceptions')

    def test_13_manual_match(self):
        """The manual match wizard confirms a cross-company match."""
        origin = self._create_document(
            amount=50000.0, doc_date=date(2026, 11, 12),
        )
        counterpart = self._create_counterpart_document(
            50000.0, date(2026, 11, 12),
        )
        wizard = self.env['intercompany.match.wizard'].create({
            'origin_document_id': origin.id,
            'counterpart_document_id': counterpart.id,
            'matched_amount': 50000.0,
            'difference_amount': 0.0,
        })
        wizard.action_confirm()
        match = self.env['intercompany.match'].search([
            ('document_id', '=', origin.id),
            ('counterpart_document_id', '=', counterpart.id),
        ], limit=1)
        self.assertTrue(match)
        self.assertEqual(match.state, 'confirmed')
        self.assertEqual(match.match_method, 'manual')
        print('\n[PHASE2-13] manual match confirmed')

    def test_14_exception_lifecycle(self):
        """Exceptions can be assigned, resolved with a note, and ignored."""
        exception = self.env['intercompany.exception'].create({
            'name': 'Test exception',
            'type': 'manual_review',
            'severity': 'medium',
            'state': 'open',
        })
        exception.action_assign()
        self.assertEqual(exception.state, 'in_review')
        self.assertTrue(exception.assigned_to)
        exception.action_resolve(note='Checked and cleared')
        self.assertEqual(exception.state, 'resolved')
        self.assertTrue(exception.resolved_by)
        ignored = self.env['intercompany.exception'].create({
            'name': 'Ignore me',
            'type': 'manual_review',
            'severity': 'low',
            'state': 'open',
        })
        ignored.action_ignore(note='False positive')
        self.assertEqual(ignored.state, 'ignored')
        print('\n[PHASE2-14] exception lifecycle passed')

    def test_15_overdue_counterpart(self):
        """An overdue counterpart draft creates an exception."""
        doc = self._create_document(
            amount=50000.0, doc_date=date(2026, 11, 1),
        )
        doc.agreement_state = 'counterpart_draft'
        self.env['intercompany.document']._cron_overdue_counterparts()
        exception = self.env['intercompany.exception'].search([
            ('document_id', '=', doc.id),
            ('type', '=', 'unposted'),
        ], limit=1)
        self.assertTrue(exception)
        print('\n[PHASE2-15] overdue counterpart exception created')

    def test_16_backfill_preview(self):
        """The read-only backfill preview reports the 68↔1 tie-out."""
        wizard = self.env['intercompany.backfill.wizard'].create({
            'group_id': self.group.id,
            'origin_company_id': self.company68.id,
            'counterpart_company_id': self.company1.id,
            'date_from': date(2026, 9, 1),
            'date_to': date(2026, 11, 30),
        })
        wizard.action_preview()
        self.assertGreater(wizard.origin_count, 0)
        self.assertGreater(wizard.counterpart_count, 0)
        self.assertTrue(wizard.preview)
        print('\n[PHASE3-18] backfill preview: origin=%s counterpart=%s matched=%s missing=%s' % (
            wizard.origin_count, wizard.counterpart_count,
            wizard.matched_count, wizard.missing_count,
        ))