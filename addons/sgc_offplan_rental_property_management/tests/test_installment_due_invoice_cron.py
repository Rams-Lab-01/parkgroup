# SPDX-License-Identifier: OPL-1
"""Installments are invoiced 7 days before their due date by
sale.contract.installment._cron_generate_due_invoices, and the buyer's open
advance receipt is applied to the new invoice. Past-due uninvoiced
(migrated) installments are never back-billed; an installment whose invoice
was cancelled is invoiced again.
"""
from datetime import timedelta

from odoo import fields
from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install", "installment_cron")
class TestInstallmentDueInvoiceCron(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.today = fields.Date.context_today(cls.env["sale.contract.installment"])
        project = cls.env["property.project"].create({"name": "CRON Project", "company_id": cls.env.company.id})
        prop = cls.env["property.details"].create({
            "name": "CRON Unit", "project_id": project.id, "company_id": cls.env.company.id,
        })
        cls.buyer = cls.env["res.partner"].create({"name": "CRON Buyer"})
        cls.contract = cls.env["sale.contract"].create({
            "property_id": prop.id, "buyer_id": cls.buyer.id,
            "sale_price": 100000.0,
        })
        cls.contract.state = "spa_signed"
        Inst = cls.env["sale.contract.installment"]
        mk = lambda name, days: Inst.create({"contract_id": cls.contract.id, "name": name, "amount": 1000.0,
                                            "due_date": cls.today + timedelta(days=days)})
        cls.due_soon, cls.due_later, cls.past_due = mk("soon", 3), mk("later", 20), mk("past", -1)

    def test_invoices_window_only_and_applies_advance(self):
        journal = self.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", self.env.company.id)], limit=1)
        pay = self.env["account.payment"].create({
            "payment_type": "inbound", "partner_type": "customer", "partner_id": self.buyer.id,
            "amount": 1000.0, "journal_id": journal.id,
        })
        pay.action_post()

        self.env["sale.contract.installment"]._cron_generate_due_invoices(days_before=7)

        inv = self.due_soon.invoice_id
        self.assertTrue(inv, "installment due in 3 days must be invoiced")
        self.assertEqual(inv.state, "posted")
        self.assertEqual(inv.sold_id, self.contract)
        self.assertIn(inv.payment_state, ("paid", "in_payment"), "open advance must be applied")
        self.assertFalse(self.due_later.invoice_id, "installment due in 20 days must wait")
        self.assertFalse(self.past_due.invoice_id, "past-due uninvoiced installment must not be back-billed")

    def test_cancelled_invoice_is_reissued(self):
        Inst = self.env["sale.contract.installment"]
        Inst._cron_generate_due_invoices(days_before=7)
        first = self.due_soon.invoice_id
        first.button_cancel()
        Inst._cron_generate_due_invoices(days_before=7)
        self.assertTrue(self.due_soon.invoice_id)
        self.assertNotEqual(self.due_soon.invoice_id, first)
        self.assertEqual(self.due_soon.invoice_id.state, "posted")
