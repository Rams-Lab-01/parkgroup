# -*- coding: utf-8 -*-
"""Statement of Account: calculation, historical cut-offs, ageing direction,
unit filter disclosure and rendered artefacts.

Tagged post_install per the estate convention.  RUN ON A CLONE ONLY:
    odoo -d <clone> -u sgc_soa_report --test-enable --stop-after-init

Amounts are asserted against the *posted* document total (tax included as the
tenant configures it), never against the entered price, so the suite stays
valid whatever the default VAT setup is.
"""

import io
import unittest
from datetime import date, timedelta
from uuid import uuid4

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

JAN10 = date(2026, 1, 10)
FEB09 = date(2026, 2, 9)
FEB10 = date(2026, 2, 10)
FEB28 = date(2026, 2, 28)
MAR12 = date(2026, 3, 12)
MAR05 = date(2026, 3, 5)
MAR31 = date(2026, 3, 31)


@tagged("post_install", "-at_install")
class TestSoaService(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.sale_journal = cls.env["account.journal"].search([
            ("company_id", "=", cls.company.id), ("type", "=", "sale")], limit=1)
        cls.purchase_journal = cls.env["account.journal"].search([
            ("company_id", "=", cls.company.id), ("type", "=", "purchase")],
            limit=1)
        cls.bank_journal = cls.env["account.journal"].search([
            ("company_id", "=", cls.company.id), ("type", "=", "bank")], limit=1)
        if not (cls.sale_journal and cls.purchase_journal and cls.bank_journal):
            raise unittest.SkipTest(
                "Tenant journals missing - SOA tests need a restored clone.")
        cls.product = cls.env["product.product"].create({
            "name": "SOA test service %s" % uuid4().hex[:6],
            "type": "service",
            "list_price": 1.0,
        })
        cls.customer = cls.env["res.partner"].create({
            "name": "SOA Customer %s" % uuid4().hex[:6],
            "customer_rank": 1,
        })
        cls.vendor = cls.env["res.partner"].create({
            "name": "SOA Vendor %s" % uuid4().hex[:6],
            "supplier_rank": 1,
        })
        cls.service = cls.env["sgc.soa.service"]

    # ------------------------------------------------------------------
    # Fixtures
    # ------------------------------------------------------------------
    def _invoice(self, partner, inv_date, amount, due_date=None,
                 move_type="out_invoice"):
        journal = (self.sale_journal
                   if move_type in ("out_invoice", "out_refund")
                   else self.purchase_journal)
        move = self.env["account.move"].create({
            "move_type": move_type,
            "partner_id": partner.id,
            "journal_id": journal.id,
            "invoice_date": inv_date,
            "date": inv_date,
            "invoice_date_due": due_date or inv_date + timedelta(days=30),
            "invoice_line_ids": [(0, 0, {
                "product_id": self.product.id,
                "quantity": 1.0,
                "price_unit": amount,
            })],
        })
        move.action_post()
        return move

    def _payment(self, move, pay_date, amount):
        wizard = self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=move.ids).create({
                "payment_date": pay_date,
                "amount": amount,
                "journal_id": self.bank_journal.id,
            })
        wizard.action_create_payments()

    def _wizard(self, partner, date_from, date_to, statement_type="customer",
                unit_id=None):
        return self.env["sgc.soa.statement.wizard"].create({
            "statement_type": statement_type,
            "partner_id": partner.id,
            "company_id": self.company.id,
            "date_from": date_from,
            "date_to": date_to,
            "unit_id": unit_id.id if unit_id else False,
        })

    def _prepare(self, partner, date_from, date_to, statement_type="customer",
                 unit_ids=None):
        return self.service.prepare(partner, self.company, date_from, date_to,
                                    statement_type=statement_type,
                                    unit_ids=unit_ids)

    def _assert_reconciles(self, data):
        self.assertAlmostEqual(
            data["integrity_delta"], 0.0, places=2,
            msg="Ledger closing must equal the summed open documents.")
        self.assertAlmostEqual(
            data["closing"], data["opening"] + data["net_movements"], places=2)

    def _customer(self, label):
        return self.env["res.partner"].create({
            "name": "SOA %s %s" % (label, uuid4().hex[:6]),
            "customer_rank": 1,
        })

    # ------------------------------------------------------------------
    # 1-2: structure, empty statement, ledger totals and ageing buckets
    # ------------------------------------------------------------------
    def test_empty_statement(self):
        lonely = self.env["res.partner"].create({
            "name": "SOA Empty %s" % uuid4().hex[:6]})
        data = self._prepare(lonely, JAN10, MAR31)
        self.assertTrue(data["period_empty"])
        self.assertEqual(data["rows"], [])
        self.assertEqual(data["docs_open"], [])
        self.assertAlmostEqual(data["opening"], 0.0)
        self.assertAlmostEqual(data["closing"], 0.0)
        self._assert_reconciles(data)

    def test_ledger_balances_and_ageing(self):
        customer = self._customer("Ledger")
        inv1 = self._invoice(customer, JAN10, 1000.0, FEB09)
        inv2 = self._invoice(customer, FEB10, 500.0, MAR12)
        amt1, amt2 = inv1.amount_total, inv2.amount_total
        data = self._prepare(customer, date(2026, 1, 1), MAR31)
        self.assertAlmostEqual(data["opening"], 0.0)
        self.assertAlmostEqual(data["movements_debit"], amt1 + amt2)
        self.assertAlmostEqual(data["closing"], amt1 + amt2)
        self.assertAlmostEqual(data["net_open"], amt1 + amt2)
        self.assertEqual(len(data["rows"]), 2)
        # Jan invoice overdue 50 days at MAR31 -> 31-60; Feb invoice 19 days -> 1-30
        self.assertAlmostEqual(data["ageing"]["b31_60"], amt1)
        self.assertAlmostEqual(data["ageing"]["b1_30"], amt2)
        self.assertAlmostEqual(data["ageing"]["not_due"], 0.0)
        self.assertAlmostEqual(data["ageing_total"], amt1 + amt2)
        self._assert_reconciles(data)

    # ------------------------------------------------------------------
    # 3-5: payments, allocations, historical cut-off
    # ------------------------------------------------------------------
    def test_partial_payment_allocations(self):
        customer = self._customer("Partial")
        invoice = self._invoice(customer, JAN10, 1000.0, FEB09)
        amount = invoice.amount_total
        self._payment(invoice, MAR05, 400.0)
        data = self._prepare(customer, date(2026, 1, 1), MAR31)
        self.assertAlmostEqual(data["movements_debit"], amount)
        self.assertAlmostEqual(data["movements_credit"], 400.0)
        self.assertAlmostEqual(data["closing"], amount - 400.0)
        self.assertAlmostEqual(data["net_open"], amount - 400.0)
        self.assertEqual(len(data["allocations"]), 1)
        self.assertAlmostEqual(data["allocations"][0]["applied_amount"], 400.0)
        self.assertAlmostEqual(data["unapplied_total"], 0.0)
        self._assert_reconciles(data)

    def test_full_payment_zero_balance(self):
        customer = self._customer("Full")
        invoice = self._invoice(customer, JAN10, 750.0, FEB09)
        self._payment(invoice, MAR05, invoice.amount_total)
        data = self._prepare(customer, date(2026, 1, 1), MAR31)
        self.assertAlmostEqual(data["closing"], 0.0)
        self.assertEqual(data["docs_open"], [])
        self._assert_reconciles(data)

    def test_historical_cutoff_uses_partials_not_today(self):
        """A payment after the cut-off must not reduce the earlier statement."""
        customer = self._customer("Cutoff")
        invoice = self._invoice(customer, JAN10, 1000.0, FEB09)
        amount = invoice.amount_total
        self._payment(invoice, MAR05, 400.0)

        before = self._prepare(customer, date(2026, 1, 1), FEB28)
        self.assertAlmostEqual(before["closing"], amount)
        self.assertAlmostEqual(before["net_open"], amount)
        self.assertEqual(before["allocations"], [])
        self._assert_reconciles(before)

        after = self._prepare(customer, date(2026, 1, 1), MAR31)
        self.assertAlmostEqual(after["closing"], amount - 400.0)
        self.assertAlmostEqual(after["net_open"], amount - 400.0)
        self._assert_reconciles(after)

    # ------------------------------------------------------------------
    # 6: credit notes stay out of the overdue buckets
    # ------------------------------------------------------------------
    def test_credit_note_reduces_balance(self):
        customer = self._customer("Credit")
        invoice = self._invoice(customer, JAN10, 1000.0, FEB09)
        refund = self._invoice(customer, FEB10, 300.0, MAR12,
                               move_type="out_refund")
        amt1, amt2 = invoice.amount_total, refund.amount_total
        data = self._prepare(customer, date(2026, 1, 1), MAR31)
        self.assertAlmostEqual(data["closing"], amt1 - amt2)
        self.assertAlmostEqual(data["net_open"], amt1 - amt2)
        self.assertAlmostEqual(data["ageing"]["credits"], -amt2)
        self.assertAlmostEqual(data["ageing_total"], amt1)
        self._assert_reconciles(data)

    # ------------------------------------------------------------------
    # 7: vendor statement direction and terminology
    # ------------------------------------------------------------------
    def test_vendor_statement_direction(self):
        bill = self._invoice(self.vendor, JAN10, 2000.0, FEB09,
                             move_type="in_invoice")
        amount = bill.amount_total
        self._payment(bill, MAR05, 500.0)
        data = self._prepare(self.vendor, date(2026, 1, 1), MAR31,
                             statement_type="vendor")
        self.assertEqual(data["type_label"], "Vendor")
        # payable direction: bills credit, payments debit
        self.assertAlmostEqual(data["movements_credit"], amount)
        self.assertAlmostEqual(data["movements_debit"], 500.0)
        self.assertAlmostEqual(data["closing"], amount - 500.0)
        self.assertAlmostEqual(data["net_open"], amount - 500.0)
        self.assertFalse(data["show_units"])
        self._assert_reconciles(data)

    # ------------------------------------------------------------------
    # 8: opening balance before the period
    # ------------------------------------------------------------------
    def test_opening_balance_before_period(self):
        customer = self._customer("Opening")
        invoice = self._invoice(customer, JAN10, 1200.0, FEB09)
        amount = invoice.amount_total
        data = self._prepare(customer, date(2026, 2, 1), FEB28)
        self.assertAlmostEqual(data["opening"], amount)
        self.assertEqual(data["rows"], [])
        self.assertTrue(data["period_empty"])
        self.assertAlmostEqual(data["closing"], amount)
        self.assertAlmostEqual(data["net_open"], amount)
        self.assertEqual(len(data["docs_open"]), 1)
        self._assert_reconciles(data)

    # ------------------------------------------------------------------
    # 9: validation
    # ------------------------------------------------------------------
    def test_invalid_period_raises(self):
        with self.assertRaises(ValueError):
            self._prepare(self.customer, MAR31, JAN10)
        wizard = self._wizard(self.customer, MAR31, JAN10)
        with self.assertRaises(UserError):
            wizard._prepare_data()

    # ------------------------------------------------------------------
    # 10: unit filter disclosure
    # ------------------------------------------------------------------
    def test_unit_filter_disclosure(self):
        if "property.details" not in self.env:
            self.skipTest("Property module not installed.")
        if "manual_property_id" not in self.env["account.move"]._fields:
            self.skipTest("Unit link module not installed.")
        try:
            unit_a = self.env["property.details"].create(
                {"name": "SOA Unit A %s" % uuid4().hex[:4]})
            unit_b = self.env["property.details"].create(
                {"name": "SOA Unit B %s" % uuid4().hex[:4]})
        except Exception:  # tenant-specific mandatory fields
            self.skipTest("Cannot create a test property on this tenant.")
        customer = self._customer("Units")
        inv_a = self._invoice(customer, JAN10, 1000.0, FEB09)
        inv_b = self._invoice(customer, FEB10, 700.0, MAR12)
        inv_a.write({"manual_property_id": unit_a.id})
        inv_b.write({"manual_property_id": unit_b.id})
        self.assertEqual(inv_a.property_id, unit_a)
        self.assertEqual(inv_b.property_id, unit_b)
        amt_a, amt_b = inv_a.amount_total, inv_b.amount_total

        full = self._prepare(customer, date(2026, 1, 1), MAR31)
        self.assertAlmostEqual(full["closing"], amt_a + amt_b)

        filtered = self._prepare(customer, date(2026, 1, 1), MAR31,
                                 unit_ids=[unit_a.id])
        self.assertTrue(filtered["unit_applied"])
        self.assertAlmostEqual(filtered["closing"], amt_a)
        self.assertAlmostEqual(filtered["net_open"], amt_a)
        self.assertEqual(filtered["excluded_count"], 1)
        self.assertAlmostEqual(filtered["excluded_net"], amt_b)
        self.assertIn(unit_a.name, filtered["unit_names"])
        self._assert_reconciles(filtered)

    # ------------------------------------------------------------------
    # 11: company isolation
    # ------------------------------------------------------------------
    def test_company_isolation(self):
        other = self.env["res.company"].search(
            [("id", "!=", self.company.id)], limit=1)
        if not other:
            self.skipTest("Single-company database.")
        journal = self.env["account.journal"].search([
            ("company_id", "=", other.id), ("type", "=", "sale")], limit=1)
        if not journal:
            self.skipTest("Second company has no sales journal on this clone.")
        customer = self._customer("Multi")
        own = self._invoice(customer, JAN10, 250.0, FEB09)
        other_move = self.env["account.move"].with_company(other).create({
            "move_type": "out_invoice",
            "partner_id": customer.id,
            "journal_id": journal.id,
            "invoice_date": JAN10,
            "date": JAN10,
            "invoice_line_ids": [(0, 0, {
                "product_id": self.product.id,
                "quantity": 1.0,
                "price_unit": 999.0,
            })],
        })
        other_move.action_post()
        data = self._prepare(customer, date(2026, 1, 1), MAR31)
        self.assertAlmostEqual(data["closing"], own.amount_total)
        self._assert_reconciles(data)

    # ------------------------------------------------------------------
    # 12-13: rendered artefacts (same dataset feeds both)
    # ------------------------------------------------------------------
    def test_xlsx_render(self):
        customer = self._customer("Xlsx")
        self._invoice(customer, JAN10, 1000.0, FEB09)
        wizard = self._wizard(customer, date(2026, 1, 1), MAR31)
        result = self.env["ir.actions.report"]._render_xlsx(
            "sgc_soa_report.soa_report_xlsx", wizard.ids, {})
        content = result[0] if isinstance(result, (tuple, list)) else result
        self.assertTrue(content and content[:2] == b"PK")
        from openpyxl import load_workbook
        book = load_workbook(io.BytesIO(content))
        self.assertEqual(book.sheetnames,
                         ["Summary", "Transactions", "Payments", "Ageing"])
        sheet = book["Transactions"]
        self.assertEqual(sheet.cell(row=1, column=1).value, "DATE")
        self.assertEqual(sheet.cell(row=2, column=2).value, "Opening balance")

    def test_pdf_render(self):
        customer = self._customer("Pdf")
        self._invoice(customer, JAN10, 1000.0, FEB09)
        wizard = self._wizard(customer, date(2026, 1, 1), MAR31)
        result = self.env["ir.actions.report"]._render_qweb_pdf(
            "sgc_soa_report.soa_report_pdf", wizard.ids)
        content = result[0] if isinstance(result, (tuple, list)) else result
        self.assertTrue(content)
        self.assertEqual(content[:4], b"%PDF")
        self.assertGreater(len(content), 5000)
