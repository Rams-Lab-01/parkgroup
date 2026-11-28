# SPDX-License-Identifier: OPL-1
"""An installment's percentage is worked out from its amount and the contract sale price,
unless the caller sets one (plans generated from a payment schedule do)."""
from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install", "installment_pct")
class TestInstallmentPercentage(TransactionCase):
    def test_percentage_from_amount(self):
        project = self.env["property.project"].create({"name": "PCT Project", "company_id": self.env.company.id})
        prop = self.env["property.details"].create({
            "name": "PCT Unit", "project_id": project.id, "company_id": self.env.company.id})
        buyer = self.env["res.partner"].create({"name": "PCT Buyer"})
        contract = self.env["sale.contract"].create({"property_id": prop.id, "buyer_id": buyer.id, "sale_price": 552869.10})
        Inst = self.env["sale.contract.installment"]
        down = Inst.create({"contract_id": contract.id, "name": "Down", "amount": 110573.82})
        month = Inst.create({"contract_id": contract.id, "name": "M1", "amount": 5528.69})
        kept = Inst.create({"contract_id": contract.id, "name": "Set", "amount": 5528.69, "percentage": 1.5})
        self.assertEqual(down.percentage, 20.0)
        self.assertEqual(month.percentage, 1.0)
        self.assertEqual(kept.percentage, 1.5, "an explicit percentage must be kept on create")
        contract.sale_price = 1105738.20
        self.assertEqual(down.percentage, 10.0, "follows the sale price when it changes")
