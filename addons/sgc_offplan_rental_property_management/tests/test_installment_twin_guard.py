# SPDX-License-Identifier: OPL-1
"""Generating an installment's invoice must not bill an obligation a posted invoice already bills.

Contract 559: the PGRE invoice for Installment 2 was paid, the locally generated copy stayed
unpaid and follow-up showed 498,163.13 overdue. Identity = company + currency + buyer +
installment number + amount + a consistent contract link; equal amounts alone never match, and
anything ambiguous is held for review instead of being linked.
"""
from odoo import fields
from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install", "installment_twin")
class TestInstallmentTwinGuard(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # _obligation_busy re-reads on a second cursor; share this test's transaction so it sees the fixtures
        cls.registry_enter_test_mode_cls()
        cls.Inst = cls.env["sale.contract.installment"]
        cls.Move = cls.env["account.move"]
        cls.today = fields.Date.context_today(cls.Inst)
        cls.project = cls.env["property.project"].create({"name": "TWIN Project", "company_id": cls.env.company.id})
        cls.buyer = cls.env["res.partner"].create({"name": "TWIN Buyer"})
        cls.contract = cls._contract(cls, "TWIN Unit A")
        cls.inst = cls._inst(cls, cls.contract, "Installment 2")

    # ---- fixtures -----------------------------------------------------------------------
    def _contract(self, unit_name, buyer=None):
        unit = self.env["property.details"].create({
            "name": unit_name, "project_id": self.project.id, "company_id": self.env.company.id})
        return self.env["sale.contract"].create({
            "property_id": unit.id, "buyer_id": (buyer or self.buyer).id, "sale_price": 100000.0})

    def _inst(self, contract, name, amount=1000.0):
        return self.Inst.create({"contract_id": contract.id, "name": name, "amount": amount, "due_date": self.today})

    def _posted(self, ref, partner=None, amount=1000.0, **extra):
        move = self.Move.create(dict({
            "move_type": "out_invoice", "partner_id": (partner or self.buyer).id,
            "invoice_date": self.today, "ref": ref,
            "invoice_line_ids": [(0, 0, {"name": "x", "quantity": 1, "price_unit": amount})],
        }, **extra))
        move.action_post()
        return move

    def _count(self, partner=None):
        return self.Move.search_count([("move_type", "=", "out_invoice"),
                                       ("partner_id", "=", (partner or self.buyer).id)])

    def _generate(self, inst=None):
        (inst or self.inst)._generate_invoices(post=True)

    def _flagged(self, contract=None):
        return any("needs review" in (m.body or "") for m in (contract or self.contract).message_ids)

    # ---- the 559 mechanism ----------------------------------------------------------------
    def test_import_first_generator_second_links_instead_of_billing_twice(self):
        twin = self._posted("[PRES] OC/2026/0301 - Installment 2")
        before = self._count()
        self._generate()
        self.assertEqual(self.inst.invoice_id, twin)
        self.assertEqual(self._count(), before, "no second invoice may be created")

    def test_repeated_generation_is_idempotent(self):
        twin = self._posted("[PRES] OC/2026/0301 - Installment 2")
        self._generate()
        self._generate()
        self.assertEqual(self.inst.invoice_id, twin)
        self.assertEqual(self._count(), 1)

    # ---- identity boundaries --------------------------------------------------------------
    def test_equal_amount_with_another_installment_number_is_not_a_twin(self):
        self._posted("[PRES] OC/2026/0301 - Installment 3")
        before = self._count()
        self._generate()
        self.assertEqual(self._count(), before + 1)
        self.assertEqual(self.inst.invoice_id.state, "posted")

    def test_other_amount_is_not_a_twin(self):
        self._posted("[PRES] OC/2026/0301 - Installment 2", amount=1000.01)
        self._generate()
        self.assertEqual(self._count(), 2)

    def test_changed_buyer_is_not_matched_automatically(self):
        old_buyer = self.env["res.partner"].create({"name": "TWIN Previous Buyer"})
        twin = self._posted("[PRES] OC/2026/0301 - Installment 2", partner=old_buyer)
        self._generate()
        self.assertNotEqual(self.inst.invoice_id, twin)
        self.assertEqual(self.inst.invoice_id.partner_id, self.buyer)

    def test_other_company_is_isolated(self):
        twin = self._posted("[PRES] OC/2026/0301 - Installment 2")      # main company
        self.contract.company_id = self.env["res.company"].create({"name": "TWIN Co 2"})
        self._generate()
        self.assertNotEqual(self.inst.invoice_id, twin, "an invoice of another company is never a twin")
        self.assertFalse(self.Inst.search([("invoice_id", "=", twin.id)]))

    def test_company_the_contract_is_already_billed_in_counts(self):
        """Migrated ledgers bill a contract in another entity than the contract's own company."""
        spv = self.env["res.company"].create({"name": "TWIN SPV"})
        self.contract.company_id = spv                       # contract master data in another company ...
        first = self._inst(self.contract, "Installment 1")
        first.invoice_id = self._posted("[PRES] OC/2026/0301 - Installment 1")   # ... but already billed in the main company
        twin = self._posted("[PRES] OC/2026/0301 - Installment 2")
        self._generate()
        self.assertEqual(self.inst.invoice_id, twin)

    def test_other_currency_is_isolated(self):
        usd = self.env.ref("base.USD")
        usd.active = True
        if usd == self.env.company.currency_id:
            self.skipTest("company currency is USD")
        twin = self._posted("[PRES] OC/2026/0301 - Installment 2", currency_id=usd.id)
        self._generate()
        self.assertNotEqual(self.inst.invoice_id, twin)

    # ---- contract links -------------------------------------------------------------------
    def test_twin_tied_to_another_contract_is_never_taken(self):
        other = self._contract("TWIN Unit B")
        self._posted("[PRES] OC/2026/0301 - Installment 2", sold_id=other.id)
        self._generate()
        self.assertEqual(self._count(), 2)
        self.assertFalse(self._flagged())

    def test_twin_tied_to_this_contract_is_taken_even_when_buyer_has_a_second_contract(self):
        other = self._contract("TWIN Unit B")
        self._inst(other, "Installment 2")
        twin = self._posted("[PRES] OC/2026/0301 - Installment 2", sold_id=self.contract.id)
        self._generate()
        self.assertEqual(self.inst.invoice_id, twin)

    def test_same_buyer_two_contracts_identical_installments_unlinked_twin_is_held(self):
        other = self._contract("TWIN Unit B")
        self._inst(other, "Installment 2")
        twin = self._posted("[PRES] OC/2026/0301 - Installment 2")
        before = self._count()
        self._generate()
        self.assertFalse(self.inst.invoice_id, "ambiguous: nothing may be linked or created")
        self.assertEqual(self._count(), before)
        self.assertTrue(self._flagged())
        self.assertFalse(self.Inst.search([("invoice_id", "=", twin.id)]))

    def test_unit_differs_is_not_a_twin(self):
        if "manual_property_id" not in self.Move._fields:
            self.skipTest("sgc_unit_link not installed")
        other = self._contract("TWIN Unit B")
        self._posted("[PRES] OC/2026/0301 - Installment 2", manual_property_id=other.property_id.id)
        self._generate()
        self.assertEqual(self._count(), 2)

    def test_conflicting_contract_fields_are_reported_not_trusted(self):
        if "sgc_sale_contract_id" not in self.Move._fields:
            self.skipTest("sgc_sales_compliance_gate not installed")
        other = self._contract("TWIN Unit B")
        twin = self._posted("[PRES] OC/2026/0301 - Installment 2")
        twin.write({"sold_id": self.contract.id, "sgc_sale_contract_id": other.id})
        before = self._count()
        self._generate()
        self.assertFalse(self.inst.invoice_id)
        self.assertEqual(self._count(), before)
        self.assertTrue(self._flagged())

    # ---- candidate quality ----------------------------------------------------------------
    def test_several_eligible_candidates_are_held(self):
        self._posted("[PRES] OC/2026/0301 - Installment 2")
        self._posted("[PBR] OC/2026/0301 - Installment 2")
        before = self._count()
        self._generate()
        self.assertFalse(self.inst.invoice_id)
        self.assertEqual(self._count(), before)
        self.assertTrue(self._flagged())

    def test_draft_candidate_is_held_not_linked(self):
        draft = self.Move.create({
            "move_type": "out_invoice", "partner_id": self.buyer.id, "invoice_date": self.today,
            "ref": "[PRES] OC/2026/0301 - Installment 2",
            "invoice_line_ids": [(0, 0, {"name": "x", "quantity": 1, "price_unit": 1000.0})]})
        self._generate()
        self.assertFalse(self.inst.invoice_id)
        self.assertEqual(draft.state, "draft")
        self.assertTrue(self._flagged())

    def test_cancelled_invoice_is_not_a_twin(self):
        twin = self._posted("[PRES] OC/2026/0301 - Installment 2")
        twin.button_cancel()
        self._generate()
        self.assertNotEqual(self.inst.invoice_id, twin)
        self.assertEqual(self.inst.invoice_id.state, "posted")

    def test_credited_invoice_is_not_a_twin(self):
        twin = self._posted("[PRES] OC/2026/0301 - Installment 2")
        reversal = twin._reverse_moves([{"ref": "credit"}])
        reversal.action_post()
        self._generate()
        self.assertNotEqual(self.inst.invoice_id, twin)

    def test_twin_already_billing_another_installment_is_skipped(self):
        twin = self._posted("[PRES] OC/2026/0301 - Installment 2")
        taken = self.Inst.create({"contract_id": self.contract.id, "name": "Installment 2",
                                  "amount": 1000.0, "due_date": self.today, "invoice_id": twin.id})
        self._generate()
        self.assertNotEqual(self.inst.invoice_id, twin)
        self.assertEqual(taken.invoice_id, twin)

    # ---- legitimate equal-amount plans must keep working ------------------------------------
    def test_legitimate_equal_installments_each_get_their_own_invoice(self):
        i3 = self._inst(self.contract, "Installment 3")
        t2 = self._posted("[PRES] OC/2026/0301 - Installment 2")
        self._generate(self.inst)
        self._generate(i3)
        self.assertEqual(self.inst.invoice_id, t2)
        self.assertNotEqual(i3.invoice_id, t2)
        self.assertEqual(self._count(), 2)

    def test_names_without_a_number_are_never_matched(self):
        plain = self._inst(self.contract, "Final payment")
        self._posted("[PRES] OC/2026/0301 - Final payment")
        self._generate(plain)
        self.assertEqual(self._count(), 2)

    # ---- sync direction: generator first, import second -------------------------------------
    def test_incoming_invoice_sees_the_local_invoice_that_already_bills_it(self):
        local = self._posted("[PRES] SC/2026/00500 Installment 2")
        self.inst.invoice_id = local
        company, currency = self.env.company, self.env.company.currency_id
        lines, invoice = self.Inst._billing_installment(
            company, currency, self.buyer, 2, 1000.0, self.contract.property_id)
        self.assertEqual((lines, invoice), (self.inst, local))

    def test_incoming_invoice_matching_two_installments_is_not_decided(self):
        other = self._contract("TWIN Unit B")
        i_other = self._inst(other, "Installment 2")
        company, currency = self.env.company, self.env.company.currency_id
        lines, invoice = self.Inst._billing_installment(company, currency, self.buyer, 2, 1000.0)
        self.assertEqual(lines, self.inst | i_other)
        self.assertFalse(invoice)
        lines, invoice = self.Inst._billing_installment(
            company, currency, self.buyer, 2, 1000.0, other.property_id)
        self.assertEqual(lines, i_other)

    def test_incoming_invoice_for_other_amount_or_number_matches_nothing(self):
        local = self._posted("[PRES] SC/2026/00500 Installment 2")
        self.inst.invoice_id = local
        company, currency = self.env.company, self.env.company.currency_id
        self.assertFalse(self.Inst._billing_installment(company, currency, self.buyer, 3, 1000.0)[0])
        self.assertFalse(self.Inst._billing_installment(company, currency, self.buyer, 2, 999.0)[0])
