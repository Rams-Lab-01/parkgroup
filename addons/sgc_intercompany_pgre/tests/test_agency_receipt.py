# -*- coding: utf-8 -*-
from datetime import date

from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestAgencyReceipt(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))

        cls.company68 = cls.env['res.company'].browse(68)
        cls.company1 = cls.env['res.company'].browse(1)
        cls.partner1 = cls.env['res.partner'].browse(1)
        cls.partner1636 = cls.env['res.partner'].browse(1636)

        cls.acc_receivable_68 = cls.env['account.account'].browse(2128)
        cls.acc_payable_1 = cls.env['account.account'].browse(3642)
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
        cls.purchase_journal_1 = cls.env['account.journal'].search([
            ('company_id', '=', cls.company1.id), ('type', '=', 'purchase'),
        ], limit=1)
        cls.general_journal_68 = cls.env['account.journal'].search([
            ('company_id', '=', cls.company68.id), ('type', '=', 'general'),
        ], limit=1)
        cls.general_journal_1 = cls.env['account.journal'].search([
            ('company_id', '=', cls.company1.id), ('type', '=', 'general'),
        ], limit=1)
        cls.bank_journal_1 = cls.env['account.journal'].search([
            ('company_id', '=', cls.company1.id), ('type', '=', 'bank'),
        ], limit=1)

        # Use existing shared IC accounts for the proof.
        cls.ic_payable = cls.env['account.account'].browse(2161)
        cls.ic_receivable = cls.env['account.account'].browse(1020)
        cls.ic_payable.with_context(
            defer_account_code_checks=True,
        ).write({'company_ids': [(4, cls.company1.id)]})
        cls.ic_receivable.with_context(
            defer_account_code_checks=True,
        ).write({'company_ids': [(4, cls.company68.id)]})
        cls.ic_receivable.write({'reconcile': True})

        cls.group = cls.env['intercompany.group'].create({
            'name': 'Park Group Agency Proof',
            'code': 'PG-AGENCY',
            'parent_company_id': cls.company68.id,
            'currency_id': cls.company68.currency_id.id,
            'member_ids': [
                (0, 0, {
                    'company_id': cls.company68.id,
                    'partner_id': cls.partner1636.id,
                    'role': 'parent',
                    'receivable_account_id': cls.ic_receivable.id,
                    'payable_account_id': cls.ic_payable.id,
                    'sales_journal_id': cls.sale_journal_68.id,
                    'purchase_journal_id': cls.purchase_journal_1.id,
                    'general_journal_id': cls.general_journal_68.id,
                }),
                (0, 0, {
                    'company_id': cls.company1.id,
                    'partner_id': cls.partner1.id,
                    'role': 'subsidiary',
                    'receivable_account_id': cls.ic_receivable.id,
                    'payable_account_id': cls.ic_payable.id,
                    'sales_journal_id': cls.sale_journal_68.id,
                    'purchase_journal_id': cls.purchase_journal_1.id,
                    'general_journal_id': cls.general_journal_1.id,
                }),
            ],
        })

        cls.transaction_type = cls.env.ref('sgc_intercompany.type_ic_invoice')
        cls.product = cls.env['product.product'].create({
            'name': 'IC Agency Commission',
            'type': 'service',
            'sale_ok': True,
            'purchase_ok': True,
        })

    @classmethod
    def _shared_account(cls, name, account_type, code, code_second, first_company, second_company):
        return cls.env['account.account'].create({
            'name': name,
            'account_type': account_type,
            'company_ids': [(6, 0, [first_company.id, second_company.id])],
            'code_mapping_ids': [
                (0, 0, {'company_id': first_company.id, 'code': code}),
                (0, 0, {'company_id': second_company.id, 'code': code_second}),
            ],
            'reconcile': True,
        })

    def setUp(self):
        super().setUp()
        self.group.write({'shadow_mode': True})

    def test_agency_receipt_from_payment(self):
        """A customer payment in company 1 settles an invoice in company 68."""
        self.group.write({'shadow_mode': False})
        customer = self.env['res.partner'].create({
            'name': 'IC Agency Customer',
        })
        customer.with_company(self.company68).write({
            'property_account_receivable_id': self.acc_receivable_68.id,
        })
        customer.with_company(self.company1).write({
            'property_account_receivable_id': self.acc_payable_1.id,
        })

        invoice = self.env['account.move'].with_company(self.company68).create({
            'company_id': self.company68.id,
            'partner_id': customer.id,
            'move_type': 'out_invoice',
            'journal_id': self.sale_journal_68.id,
            'invoice_date': date(2026, 11, 1),
            'invoice_line_ids': [(0, 0, {
                'product_id': self.product.id,
                'name': 'IC Agency Test',
                'quantity': 1,
                'price_unit': 100000.0,
                'tax_ids': [(6, 0, self.sale_tax.ids)],
            })],
        })
        invoice.action_post()
        self.assertEqual(invoice.amount_total, 105000.0)

        payment = self.env['account.payment'].with_company(self.company1).create({
            'company_id': self.company1.id,
            'partner_id': customer.id,
            'payment_type': 'inbound',
            'partner_type': 'customer',
            'amount': 105000.0,
            'currency_id': self.company1.currency_id.id,
            'date': date(2026, 11, 5),
            'journal_id': self.bank_journal_1.id,
            'payment_method_line_id': self.bank_journal_1.inbound_payment_method_line_ids[:1].id,
        })
        payment.action_post()

        doc = self.env['intercompany.document'].search([
            ('payment_id', '=', payment.id),
        ], limit=1)
        self.assertTrue(doc, 'Agency receipt document was not created')
        self.assertTrue(doc.agency_receipt)
        self.assertEqual(doc.invoice_id, invoice)
        self.assertEqual(doc.agreement_state, 'confirmed')
        self.assertEqual(doc.origin_settlement_state, 'open')
        self.assertEqual(doc.counterpart_settlement_state, 'open')
        self.assertEqual(doc.origin_move_id.state, 'posted')
        self.assertEqual(doc.counterpart_move_id.state, 'posted')

        # The customer invoice is cleared in company 68.
        self.assertEqual(invoice.payment_state, 'paid')

        # The reciprocal IC balances remain open and equal.
        ic_payable_balance = self.env['account.move.line'].search([
            ('move_id', '=', doc.origin_move_id.id),
            ('account_id', '=', self.ic_payable.id),
        ]).mapped('balance')
        ic_receivable_balance = self.env['account.move.line'].search([
            ('move_id', '=', doc.counterpart_move_id.id),
            ('account_id', '=', self.ic_receivable.id),
        ]).mapped('balance')
        self.assertEqual(sum(ic_payable_balance), -105000.0)
        self.assertEqual(sum(ic_receivable_balance), 105000.0)

        print('\n[PHASE3-19] agency receipt auto-created: payment=%s invoice=%s amount=%s' % (
            payment.display_name, invoice.name, doc.amount_total,
        ))

    def test_shadow_mode(self):
        """Shadow mode logs the proposed agency receipt without posting."""
        customer = self.env['res.partner'].create({
            'name': 'IC Shadow Customer',
        })
        customer.with_company(self.company68).write({
            'property_account_receivable_id': self.acc_receivable_68.id,
        })
        customer.with_company(self.company1).write({
            'property_account_receivable_id': self.acc_payable_1.id,
        })

        invoice = self.env['account.move'].with_company(self.company68).create({
            'company_id': self.company68.id,
            'partner_id': customer.id,
            'move_type': 'out_invoice',
            'journal_id': self.sale_journal_68.id,
            'invoice_date': date(2026, 11, 20),
            'invoice_line_ids': [(0, 0, {
                'product_id': self.product.id,
                'name': 'IC Shadow Invoice',
                'quantity': 1,
                'price_unit': 10000.0,
                'tax_ids': [(6, 0, self.sale_tax.ids)],
            })],
        })
        invoice.action_post()

        payment = self.env['account.payment'].with_company(self.company1).create({
            'company_id': self.company1.id,
            'partner_id': customer.id,
            'payment_type': 'inbound',
            'partner_type': 'customer',
            'amount': 10500.0,
            'currency_id': self.company1.currency_id.id,
            'date': date(2026, 11, 21),
            'journal_id': self.bank_journal_1.id,
            'payment_method_line_id': self.bank_journal_1.inbound_payment_method_line_ids[:1].id,
        })
        payment.action_post()

        shadow = self.env['intercompany.shadow.log'].search([
            ('payment_id', '=', payment.id),
        ], limit=1)
        self.assertTrue(shadow)
        self.assertEqual(shadow.status, 'proposed')
        self.assertEqual(shadow.invoice_id, invoice)

        doc = self.env['intercompany.document'].search([
            ('payment_id', '=', payment.id),
        ], limit=1)
        self.assertFalse(doc)

        print('\n[PHASE3-20] shadow mode logged without posting: %s' % shadow.reason)