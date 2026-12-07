from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestPaymentReceipt(AccountTestInvoicingCommon):

    def test_partial_payment_allocation_and_render(self):
        invoice = self.init_invoice('out_invoice', amounts=[1000.0], post=True)
        payment = self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=invoice.ids,
        ).create({'amount': 400.0})._create_payments()

        data = payment._sgc_receipt_data()
        self.assertEqual(len(data['rows']), 1)
        self.assertAlmostEqual(data['rows'][0]['paid'], 400.0)
        self.assertAlmostEqual(data['rows'][0]['balance'], invoice.amount_total - 400.0)
        self.assertFalse(data['unallocated'])

        html = self.env['ir.actions.report']._render_qweb_html('account.action_report_payment_receipt', payment.ids)[0]
        self.assertIn(invoice.name, html.decode())

    def test_vendor_payment_prints_generic_voucher(self):
        bill = self.init_invoice('in_invoice', amounts=[500.0], post=True)
        payment = self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=bill.ids,
        ).create({'amount': 200.0})._create_payments()

        data = payment._sgc_receipt_data()
        self.assertFalse(data['is_unit'])
        self.assertEqual(data['rows'][0]['move'], bill)

        html = self.env['ir.actions.report']._render_qweb_html('account.action_report_payment_receipt', payment.ids)[0].decode()
        self.assertIn('Payment Voucher', html)
        self.assertIn(bill.name, html)


    def test_print_voucher_button_on_payment_form(self):
        arch = self.env['account.payment'].get_views([(False, 'form')])['views']['form']['arch']
        self.assertIn('Print Voucher', arch)
        for cls in ('sgc_btn_brand', 'btn-success', 'btn-danger', 'btn-warning'):
            self.assertIn(cls, arch)


@tagged('post_install', '-at_install')
class TestOfferDescription(AccountTestInvoicingCommon):

    def test_parse_unit_description(self):
        from odoo.addons.sgc_payment_receipt.models.property_details import parse_unit_description as parse
        d = parse('ONE BEDROOM-1BHK | Suite 53.8 sqm / 579.1 sqft | Total 67.12 sqm / 722.47 sqft | '
                  'KITCHEN 2400 X 2400; BATH 1750x 1500; BALCONY 7850 X 1710)')
        self.assertEqual(d['title'], 'ONE BEDROOM-1BHK')
        self.assertEqual(d['areas'], [('Suite', '53.8', '579.1'), ('Total', '67.12', '722.47')])
        self.assertEqual(d['rooms'], [('Kitchen', '2400 x 2400'), ('Bath', '1750 x 1500'), ('Balcony', '7850 x 1710')])
        self.assertFalse(d['other'])
        self.assertIsNone(parse('Sea view, corner unit'))

    def test_offer_fee_rows(self):
        from odoo.addons.sgc_payment_receipt.models.property_details import offer_fee_rows as rows
        rules = {'oqood': ('fixed', 1050.0), 'admin': ('fixed', 3500.0), 'dld': ('percent', 4.0)}
        # DLD is always a % of the price; unit figures win; empty Oqood falls back to the project rule
        self.assertEqual(rows(930000.0, 37200.0, 4.0, 5250.0, 0.0, rules),
                         [('DLD / Registration Fee', '4% of the Sale Price', 37200.0), ('Oqood Fee', '', 1050.0), ('Admin Fee', '', 5250.0)])
        # nothing typed on the unit: 4% of the price, project rules for the rest
        self.assertEqual(rows(1000000.0, 0.0, 4.0, 0.0, 0.0, rules),
                         [('DLD / Registration Fee', '4% of the Sale Price', 40000.0), ('Oqood Fee', '', 1050.0), ('Admin Fee', '', 3500.0)])
        self.assertEqual(rows(0.0, 0.0, 4.0, 0.0, 0.0, {}), [])
