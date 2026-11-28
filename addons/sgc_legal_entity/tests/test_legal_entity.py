"""A Park Beach unit sold under a Park Residency contract is billed in the SPV that owns the project,
and a hand-made invoice in the wrong company cannot be posted."""
from datetime import timedelta

from odoo import fields
from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.exceptions import UserError
from odoo.tests import tagged


@tagged('post_install', '-at_install', 'legal_entity')
class TestLegalEntity(AccountTestInvoicingCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.spv = cls.setup_other_company(name='SPV Owner')['company']
        cls.project = cls.env['property.project'].create({
            'name': 'LE Project', 'company_id': cls.env.company.id, 'legal_company_id': cls.spv.id})
        unit = cls.env['property.details'].create({
            'name': 'LE Unit', 'project_id': cls.project.id, 'company_id': cls.env.company.id})
        cls.buyer = cls.env['res.partner'].create({'name': 'LE Buyer'})
        cls.contract = cls.env['sale.contract'].create({'property_id': unit.id, 'buyer_id': cls.buyer.id, 'sale_price': 100000.0})
        cls.contract.state = 'spa_signed'
        cls.line = cls.env['sale.contract.installment'].create({
            'contract_id': cls.contract.id, 'name': 'Installment 1', 'amount': 1000.0,
            'due_date': fields.Date.today() + timedelta(days=2)})

    def test_installment_is_billed_in_owning_company(self):
        self.line._generate_invoices(post=True)
        self.assertEqual(self.line.invoice_id.company_id, self.spv)
        self.assertEqual(self.line.invoice_id.state, 'posted')

    def test_wrong_company_invoice_is_refused(self):
        move = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': self.buyer.id, 'sold_id': self.contract.id,
            'invoice_line_ids': [(0, 0, {'name': 'x', 'quantity': 1, 'price_unit': 10.0})]})
        self.assertEqual(move.company_id, self.env.company)
        with self.assertRaises(UserError):
            move.action_post()

    def test_commission_invoice_to_developer_is_allowed(self):
        developer = self.env['res.partner'].create({'name': 'LE Developer'})
        move = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': developer.id, 'sold_id': self.contract.id,
            'invoice_line_ids': [(0, 0, {'name': 'commission', 'quantity': 1, 'price_unit': 10.0})]})
        move.action_post()
        self.assertEqual(move.state, 'posted')

    def test_wrong_company_invoice_can_be_credited(self):
        self.project.legal_company_id = False          # posted before the owner was known
        self.line._generate_invoices(post=True)
        wrong = self.line.invoice_id
        self.project.legal_company_id = self.spv
        refund = wrong._reverse_moves(cancel=True)
        self.assertEqual(refund.state, 'posted')
        self.assertEqual(wrong.payment_state, 'reversed')

    def test_project_without_owner_keeps_contract_company(self):
        self.project.legal_company_id = False
        self.line._generate_invoices(post=True)
        self.assertEqual(self.line.invoice_id.company_id, self.env.company)
