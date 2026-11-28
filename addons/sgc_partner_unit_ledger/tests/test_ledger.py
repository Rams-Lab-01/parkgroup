from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestPartnerUnitLedger(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.group_ids += cls.env.ref('account.group_account_invoice')
        project = cls.env['property.project'].sudo().create(
            {'name': 'PUL Project', 'code': 'PUL', 'company_id': cls.env.company.id})
        cls.unit = cls.env['property.details'].sudo().create({
            'name': 'PUL Unit A1', 'unit_number': 'A1', 'project_id': project.id,
            'sale_price': 1000000.0, 'company_id': cls.env.company.id})
        cls.buyer = cls.env['res.partner'].create({'name': 'PUL Buyer'})
        cls.payer = cls.env['res.partner'].create({'name': 'PUL Payer'})
        cls.contract = cls.env['sale.contract'].sudo().create({
            'property_id': cls.unit.id, 'buyer_id': cls.buyer.id, 'sale_price': 1000000.0})

    def _invoice(self, partner, amount):
        invoice = self.init_invoice('out_invoice', partner=partner, amounts=[amount])
        invoice.sold_id = self.contract
        invoice.action_post()
        return invoice

    def _rows(self, partner):
        self.env.flush_all()
        return self.env['partner.unit.summary'].search([('partner_id', '=', partner.id)])

    def test_unit_row_ties_to_receivable(self):
        invoice = self._invoice(self.buyer, 1000.0)
        # 400 settles the invoice partly: it takes the unit of the invoice it pays
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=invoice.ids).create({'amount': 400.0})._create_payments()
        # 100 is received but applied to nothing: it has no unit yet
        loose = self.env['account.payment'].create({
            'payment_type': 'inbound', 'partner_type': 'customer', 'partner_id': self.buyer.id, 'amount': 100.0})
        loose.action_post()

        rows = self._rows(self.buyer)
        unit_row = rows.filtered(lambda r: r.property_id == self.unit)
        self.assertEqual(len(unit_row), 1)
        self.assertEqual((unit_row.invoiced, unit_row.applied, unit_row.open_total), (1000.0, 400.0, 600.0))
        self.assertEqual(unit_row.contract_id, self.contract)
        self.assertEqual(unit_row.role, 'buyer')

        other = rows.filtered(lambda r: not r.property_id)
        self.assertEqual(other.unallocated, 100.0)

        # the rows add up to the customer's receivable balance in the accounts
        receivable = sum(self.env['account.move.line'].search([
            ('partner_id', '=', self.buyer.id), ('account_id.account_type', '=', 'asset_receivable'),
            ('parent_state', '=', 'posted')]).mapped('amount_residual'))
        self.assertEqual(sum(rows.mapped('net')), receivable)
        self.assertEqual(receivable, 500.0)

        self.buyer.invalidate_recordset()
        self.assertEqual(self.buyer.ledger_unit_count, 1)
        self.assertEqual(self.buyer.ledger_net, 500.0)

    def test_payer_and_buyer_both_see_the_unit(self):
        self._invoice(self.payer, 700.0)
        buyer_row = self._rows(self.buyer).filtered(lambda r: r.property_id == self.unit)
        payer_row = self._rows(self.payer).filtered(lambda r: r.property_id == self.unit)
        # the buyer holds the unit but is billed nothing; the row names who is billed
        self.assertEqual((buyer_row.role, buyer_row.invoiced, buyer_row.billed_to_id), ('buyer', 0.0, self.payer))
        self.assertEqual((payer_row.role, payer_row.open_total), ('payer', 700.0))

    def test_actions(self):
        self._invoice(self.buyer, 300.0)
        self.assertEqual(self.buyer.action_view_ledger_units()['res_model'], 'partner.unit.summary')
        self.assertEqual(self.buyer.action_view_ledger_items()['res_model'], 'partner.unit.item')
        row = self._rows(self.buyer).filtered(lambda r: r.property_id == self.unit)
        self.assertEqual(row.action_open_contract()['res_id'], self.contract.id)
        self.assertEqual(row.action_open_items()['domain'][1], ('property_id', '=', self.unit.id))

    def test_cancelled_contract_still_counts(self):
        """An open invoice on a unit whose contract was cancelled must not drop out of the balance."""
        unit2 = self.env['property.details'].sudo().create({
            'name': 'PUL Unit B1', 'unit_number': 'B1', 'project_id': self.unit.project_id.id,
            'sale_price': 500000.0, 'company_id': self.env.company.id})
        contract2 = self.env['sale.contract'].sudo().create({
            'property_id': unit2.id, 'buyer_id': self.buyer.id, 'sale_price': 500000.0})
        invoice = self.init_invoice('out_invoice', partner=self.buyer, amounts=[250.0])
        invoice.sold_id = contract2
        invoice.action_post()
        self.env.cr.execute("UPDATE sale_contract SET state = 'cancelled' WHERE id = %s", [contract2.id])
        self.env.invalidate_all()
        rows = self._rows(self.buyer)
        receivable = sum(self.env['account.move.line'].search([
            ('partner_id', '=', self.buyer.id), ('account_id.account_type', '=', 'asset_receivable'),
            ('parent_state', '=', 'posted')]).mapped('amount_residual'))
        self.assertEqual(sum(rows.mapped('net')), receivable)
        self.assertEqual(rows.filtered(lambda r: not r.property_id).open_total, 250.0)

    def test_contract_of_another_customer_is_not_borrowed(self):
        """A newer contract of someone else on the same unit must not replace the customer's own contract."""
        self.env['sale.contract'].sudo().create({
            'property_id': self.unit.id, 'buyer_id': self.payer.id, 'sale_price': 1.0})
        self._invoice(self.buyer, 100.0)
        row = self._rows(self.buyer).filtered(lambda r: r.property_id == self.unit)
        self.assertEqual((row.contract_id, row.role), (self.contract, 'buyer'))
