# SPDX-License-Identifier: OPL-1
"""A posted customer receipt pays its contract's open invoices oldest first,
and money left over raises the next installments it fully covers, dated the
receipt day. Past-due uninvoiced installments are never back-billed, a
receipt registered from an invoice is left alone, and nothing happens unless
the database switches the behaviour on.
"""
from datetime import timedelta

from odoo import fields
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.sgc_offplan_rental_property_management.models.core.account_payment import SETTLE_PARAM


@tagged("post_install", "-at_install", "installment_cron")
class TestInstallmentSettleOnPayment(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param(SETTLE_PARAM, "True")
        cls.today = fields.Date.context_today(cls.env["sale.contract.installment"])
        project = cls.env["property.project"].create({"name": "SETTLE Project", "company_id": cls.env.company.id})
        prop = cls.env["property.details"].create({
            "name": "SETTLE Unit", "project_id": project.id, "company_id": cls.env.company.id,
        })
        cls.buyer = cls.env["res.partner"].create({"name": "SETTLE Buyer"})
        cls.contract = cls.env["sale.contract"].create({
            "property_id": prop.id, "buyer_id": cls.buyer.id, "sale_price": 100000.0,
        })
        cls.contract.state = "spa_signed"
        Inst = cls.env["sale.contract.installment"]
        mk = lambda name, days: Inst.create({"contract_id": cls.contract.id, "name": name, "amount": 1000.0,
                                            "due_date": cls.today + timedelta(days=days)})
        cls.past, cls.soon, cls.later, cls.last = mk("past", -10), mk("soon", 3), mk("later", 40), mk("last", 70)
        cls.journal = cls.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", cls.env.company.id)], limit=1)

    def _pay(self, amount, **extra):
        pay = self.env["account.payment"].create(dict({
            "payment_type": "inbound", "partner_type": "customer", "partner_id": self.buyer.id,
            "amount": amount, "journal_id": self.journal.id,
        }, **extra))
        pay.action_post()
        return pay

    def test_full_payment_invoices_every_future_installment_on_the_receipt_day(self):
        self._pay(3000.0)
        for line in (self.soon, self.later, self.last):
            inv = line.invoice_id
            self.assertTrue(inv, line.name)
            self.assertEqual(inv.state, "posted")
            self.assertEqual(inv.invoice_date, self.today)
            self.assertEqual(inv.invoice_date_due, self.today)
            self.assertIn(inv.payment_state, ("paid", "in_payment"), line.name)
        self.assertFalse(self.past.invoice_id, "past-due uninvoiced installment must not be back-billed")

    def test_open_invoice_is_paid_first_and_a_partial_rest_waits(self):
        self.env["sale.contract.installment"]._cron_generate_due_invoices(days_before=5)
        self.assertTrue(self.soon.invoice_id)
        pay = self._pay(1500.0)
        self.assertIn(self.soon.invoice_id.payment_state, ("paid", "in_payment"))
        self.assertFalse(self.later.invoice_id, "500 left does not cover the next installment")
        self.assertAlmostEqual(-sum(pay._open_receivable().mapped("amount_residual")), 500.0)

    def test_receipt_registered_from_an_invoice_is_left_alone(self):
        self.env["sale.contract.installment"]._cron_generate_due_invoices(days_before=5)
        self.later._generate_invoices(post=True)
        wizard = self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=self.later.invoice_id.ids).create({})
        wizard.action_create_payments()
        self.assertIn(self.later.invoice_id.payment_state, ("paid", "in_payment"))
        self.assertEqual(self.soon.invoice_id.payment_state, "not_paid")

    def test_switched_off_does_nothing(self):
        self.env["ir.config_parameter"].sudo().set_param(SETTLE_PARAM, "False")
        self._pay(3000.0)
        self.assertFalse(self.soon.invoice_id)

    def test_contract_under_another_company_still_settles(self):
        self.contract.company_id = self.env["res.company"].create({"name": "SETTLE Parent"})
        self._pay(1000.0)
        self.assertIn(self.soon.invoice_id.payment_state, ("paid", "in_payment"))
        self.assertEqual(self.soon.invoice_id.company_id, self.env.company)

    def test_joint_name_payer_is_matched_through_its_invoices(self):
        self.env["sale.contract.installment"]._cron_generate_due_invoices(days_before=5)
        joint = self.env["res.partner"].create({"name": "SETTLE Buyer / Other"})
        inv = self.soon.invoice_id
        inv.button_draft()
        inv.partner_id = joint
        inv.action_post()
        self.assertEqual(inv.sold_id, self.contract)
        self._pay(1000.0, partner_id=joint.id)
        self.assertIn(inv.payment_state, ("paid", "in_payment"))
