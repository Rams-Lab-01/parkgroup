from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.exceptions import UserError
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestUnitLink(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.group_ids += cls.env.ref('sgc_escrow.group_escrow_user')  # picking a unit needs read access to units
        cls.project = cls.env['property.project'].sudo().create(
            {'name': 'UL Project', 'code': 'ULP', 'company_id': cls.env.company.id})
        cls.unit_a, cls.unit_b, cls.unit_c = (cls.env['property.details'].sudo().create({
            'name': 'UL Unit %s' % n, 'unit_number': n, 'project_id': cls.project.id,
            'sale_price': 1000000.0, 'company_id': cls.env.company.id}) for n in ('A1', 'B1', 'C1'))

    def _paid_invoice(self):
        invoice = self.init_invoice('out_invoice', amounts=[1000.0], post=True)
        payment = self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=invoice.ids).create({'amount': 1000.0})._create_payments()
        return invoice, payment

    def _wizard(self, records, unit):
        return self.env['unit.link.wizard'].with_context(
            active_model=records._name, active_ids=records.ids).create({'property_id': unit.id})

    def test_link_invoice_and_payment_then_clear(self):
        invoice, payment = self._paid_invoice()
        self.assertFalse(invoice.property_id)
        self.assertFalse(payment.property_id)

        wiz = self._wizard(invoice, self.unit_a)
        self.assertEqual(wiz.invoice_ids, invoice)  # preloaded from the list selection
        wiz.action_link()
        self.assertEqual(invoice.property_id, self.unit_a)
        self.assertEqual(invoice.project_id, self.project)
        # the payment derives its unit from the invoice it settles ...
        self.assertEqual(payment.property_id, self.unit_a)
        # ... until it is linked by hand to another unit
        self._wizard(payment, self.unit_b).action_link()
        self.assertEqual(payment.property_id, self.unit_b)
        self.assertEqual(payment.project_id, self.project)
        self.assertEqual(invoice.property_id, self.unit_a)

        self._wizard(payment, self.unit_b).action_unlink()
        self.assertEqual(payment.property_id, self.unit_a)  # back to the derived unit
        self._wizard(invoice, self.unit_a).action_unlink()
        self.assertFalse(invoice.property_id)
        self.assertFalse(invoice.manual_property_id)

    def test_manual_unit_wins_over_contract_unit(self):
        buyer = self.env['res.partner'].create({'name': 'UL Buyer'})
        contract = self.env['sale.contract'].sudo().create({
            'name': 'UL Contract', 'property_id': self.unit_a.id, 'buyer_id': buyer.id,
            'sale_price': 1000000.0, 'company_id': self.env.company.id})
        invoice = self.init_invoice('out_invoice', partner=buyer, amounts=[500.0], post=True)
        invoice.sold_id = contract
        self.assertEqual(invoice.property_id, self.unit_a)
        invoice.manual_property_id = self.unit_b
        self.assertEqual(invoice.property_id, self.unit_b)
        invoice.manual_property_id = False
        self.assertEqual(invoice.property_id, self.unit_a)

    def test_wizard_from_unit_form_and_validation(self):
        wiz = self.env['unit.link.wizard'].with_context(
            active_model='property.details', active_ids=self.unit_a.ids).create({})
        self.assertEqual(wiz.property_id, self.unit_a)
        with self.assertRaises(UserError):
            wiz.action_link()  # nothing picked
        wiz.invoice_ids = self.init_invoice('out_invoice', amounts=[100.0], post=True)
        wiz.property_id = False
        with self.assertRaises(UserError):
            wiz.action_link()  # no unit picked

    def test_manual_link_survives_recompute_and_contract_change(self):
        buyer = self.env['res.partner'].create({'name': 'UL Buyer 2'})
        c1, c2 = (self.env['sale.contract'].sudo().create({
            'name': name, 'property_id': unit.id, 'buyer_id': buyer.id,
            'sale_price': 1000000.0, 'company_id': self.env.company.id})
            for name, unit in (('UL C1', self.unit_a), ('UL C2', self.unit_c)))
        invoice = self.init_invoice('out_invoice', partner=buyer, amounts=[500.0], post=True)
        invoice.sold_id = c1
        invoice.manual_property_id = self.unit_b
        invoice._compute_property_unit_links()  # what the offplan install/upgrade hook runs on every invoice
        self.assertEqual(invoice.property_id, self.unit_b)
        invoice.sold_id = c2  # the contract changes
        self.assertEqual(invoice.property_id, self.unit_b)
        invoice.manual_property_id = False
        self.assertEqual(invoice.property_id, self.unit_c)  # back to the unit of the (new) contract

    def test_payment_links_survive_a_reconcile_cycle(self):
        invoice, payment = self._paid_invoice()
        invoice.manual_property_id = self.unit_a
        self.assertEqual(payment.property_id, self.unit_a)
        receivable = invoice.line_ids.filtered(lambda line: line.account_id.account_type == 'asset_receivable')
        counter = receivable.matched_credit_ids.credit_move_id
        receivable.remove_move_reconcile()
        (receivable | counter).reconcile()
        self.assertEqual(payment.property_id, self.unit_a)  # derived again from the invoice
        payment.manual_property_id = self.unit_b
        receivable.remove_move_reconcile()
        (receivable | counter).reconcile()
        self.assertEqual(payment.property_id, self.unit_b)  # its own link is never lost

    def test_credit_note_and_duplicate_keep_the_link(self):
        invoice = self.init_invoice('out_invoice', amounts=[300.0], post=True)
        invoice.manual_property_id = self.unit_b
        credit_note = invoice._reverse_moves([{'ref': 'UL reversal'}])
        self.assertEqual(credit_note.property_id, self.unit_b)
        self.assertEqual(invoice.copy().property_id, self.unit_b)
