# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""The live contract fields must survive the record rule of the invoice's company."""

from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase

#: The fields of ``sale.contract`` that reach ``account.move`` through the
#: installment lines and are therefore the ones a record rule of another
#: company can block.
LIVE_INVOICE_FIELDS = (
    'last_payment_date',
    'invoice_ids',
    'invoice_count',
    'commission_bill_ids',
    'commission_bill_count',
)


class TestCrossCompanyReads(TransactionCase):
    """A contract whose invoice is hidden by a record rule must still read."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Company = cls.env.company
        cls.project = cls.env['property.project'].create({
            'name': 'SGC Cross Company Tower',
            'company_id': cls.Company.id,
        })
        cls.unit = cls.env['property.details'].create({
            'name': 'SGC Cross Company Unit 1401',
            'project_id': cls.project.id,
            'company_id': cls.Company.id,
        })
        cls.journal = cls.env['account.journal'].search([
            ('company_id', '=', cls.Company.id),
        ], limit=1)
        cls.reader = cls.env['res.users'].create({
            'name': 'SGC Cross Company Reader',
            'login': 'sgc-cross-company-reader',
            'company_id': cls.Company.id,
            'company_ids': [(6, 0, [cls.Company.id])],
            'group_ids': [(6, 0, [cls.env.ref('base.group_user').id])],
        })
        cls.buyer = cls.env['res.partner'].create({'name': 'SGC Cross Company Buyer'})
        cls.contract = cls.env['sale.contract'].create({
            'name': 'SGC/CROSS/TEST',
            'property_id': cls.unit.id,
            'buyer_id': cls.buyer.id,
            'sale_price': 100000.0,
            'company_id': cls.Company.id,
            'state': 'draft',
        })

    def _make_invoice(self):
        """A journal entry of this company, to hang on an installment line."""
        return self.env['account.move'].sudo().create({
            'move_type': 'entry',
            'journal_id': self.journal.id,
            'company_id': self.Company.id,
            'invoice_date': '2026-02-01',
            'ref': 'SGC-CROSS-COMPANY',
        })

    def _hide_the_invoice(self, invoice):
        """A record rule that hides one journal entry from every non-superuser.

        This is the shape a multi-company estate has for the invoice of a
        contract that is booked in another company: the entry exists, the
        contract points at it, and a rule keeps it out of reach.
        """
        rule = self.env['ir.rule'].create({
            'name': 'SGC Test Hide Journal Entry',
            'model_id': self.env['ir.model']._get('account.move').id,
            'domain_force': "[('id', '=', %s)]" % invoice.id,
            'perm_read': True,
            'global': True,
        })
        self.env.registry.clear_cache()
        self.addCleanup(self._drop_rule, rule)
        return rule

    def _drop_rule(self, rule):
        rule.unlink()
        self.env.registry.clear_cache()

    # ------------------------------------------------------------------
    # Tests
    # ------------------------------------------------------------------
    def test_the_live_contract_fields_are_computed_as_superuser(self):
        """The live fields must be computed as the superuser.

        Odoo computes a *stored* computed field as the superuser by default
        and a *live* one as the user. The live fields are the ones that reach
        the invoice, so they are the ones that a record rule can block.
        """
        fields = self.env['sale.contract']._fields
        for name in LIVE_INVOICE_FIELDS:
            self.assertTrue(
                fields[name].compute,
                '%s is expected to be a computed field' % name,
            )
            self.assertTrue(
                fields[name].compute_sudo,
                '%s is expected to be computed as the superuser' % name,
            )

    def test_the_upstream_computation_is_still_the_one_that_runs(self):
        """Only the execution context is changed, never the logic."""
        fields = self.env['sale.contract']._fields
        self.assertEqual(fields['last_payment_date'].compute, '_compute_last_payment_date')
        self.assertEqual(fields['invoice_ids'].compute, '_compute_invoice_ids')
        self.assertEqual(fields['invoice_count'].compute, '_compute_invoice_ids')
        self.assertEqual(fields['commission_bill_ids'].compute, '_compute_commission_bill_ids')
        self.assertEqual(fields['commission_bill_count'].compute, '_compute_commission_bill_ids')

    def test_reading_a_contract_whose_invoice_is_blocked_works(self):
        """The contract list must not break when a rule hides the invoice."""
        invoice = self._make_invoice()
        self.env['sale.contract.installment'].create({
            'contract_id': self.contract.id,
            'name': 'SGC Cross Company Installment',
            'due_date': '2026-02-01',
            'amount': 100000.0,
            'invoice_id': invoice.id,
        })
        self._hide_the_invoice(invoice)

        reader = self.env(user=self.reader.id)

        # The rule is in force: the invoice itself is out of reach.
        with self.assertRaises(AccessError):
            reader['account.move'].browse(invoice.id).read(['id'])

        # The contract, and with it the fields that reach the invoice, are not.
        contract = reader['sale.contract'].browse(self.contract.id)
        self.assertEqual(contract.invoice_count, 1)
        self.assertEqual(contract.invoice_ids, invoice)
        self.assertFalse(contract.last_payment_date)
        self.assertEqual(contract.commission_bill_count, 0)

    def test_the_stored_siblings_keep_their_value(self):
        """A stored field is read from the database and is not recomputed."""
        invoice = self._make_invoice()
        self.env['sale.contract.installment'].create({
            'contract_id': self.contract.id,
            'name': 'SGC Cross Company Installment',
            'due_date': '2026-02-01',
            'amount': 100000.0,
            'invoice_id': invoice.id,
        })
        self._hide_the_invoice(invoice)

        reader = self.env(user=self.reader.id)
        contract = reader['sale.contract'].browse(self.contract.id)
        self.assertEqual(contract.balance_due, contract.sale_price)
        self.assertEqual(contract.collection_pct, 0.0)
