from odoo import fields
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install', 'dash_filters')
class TestDashboardFilters(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Prop = cls.env['property.details']
        cls.p1 = cls.env['property.project'].create({'name': 'Dash Tower A'})
        cls.p2 = cls.env['property.project'].create({'name': 'Dash Tower B'})

    def test_garbage_filters_are_ignored_safely(self):
        for bad in (None, 'x', [], {'project_ids': ['1; drop table', None], 'broker_id': 'abc',
                                    'date_from': 'not a date'}):
            result = self.Prop.get_development_kpis(bad)
            self.assertIsInstance(result, dict)
            self.assertIn('total_units', result)

    def test_kpis_follow_the_project_filter(self):
        self.Prop.create({'name': 'A1', 'project_id': self.p1.id})
        self.Prop.create({'name': 'A2', 'project_id': self.p1.id})
        self.Prop.create({'name': 'B1', 'project_id': self.p2.id})
        a = self.Prop.get_development_kpis({'project_ids': [self.p1.id]})
        b = self.Prop.get_development_kpis({'project_ids': [self.p2.id]})
        self.assertEqual((a['total_units'], b['total_units']), (2, 1))
        self.assertGreaterEqual(self.Prop.get_development_kpis()['total_units'], 3)

    def test_overdue_payment_kpi(self):
        """The dashboard exposes the overdue-payment card data; Balance Due is
        no longer a KPI (it stays in the payload for the DSO drill-down)."""
        data = self.Prop.get_development_kpis()
        self.assertIn('overdue_amount', data)
        self.assertIn('overdue_installments', data)
        self.assertIn('overdue_contracts', data)
        self.assertIsInstance(data['overdue_amount'], float)

    def test_contract_invoice_button_sees_every_link(self):
        """The contract's Invoices smart button must not hide invoices that
        were not generated from an installment (migrated, fee, commission)."""
        unit = self.env['property.details'].create({
            'name': 'Dash Unit 1', 'project_id': self.p1.id,
        })
        buyer = self.env['res.partner'].create({'name': 'Dash Buyer'})
        contract = self.env['sale.contract'].create({
            'property_id': unit.id, 'buyer_id': buyer.id,
        })
        invoice = self.env['account.move'].create({
            'move_type': 'out_invoice',
            'partner_id': buyer.id,
            'sold_id': contract.id,
            'invoice_date': fields.Date.today(),
            'invoice_line_ids': [(0, 0, {
                'name': 'Fee', 'quantity': 1.0, 'price_unit': 100.0,
            })],
        })
        self.assertIn(invoice, contract.invoice_ids)
        self.assertEqual(contract.invoice_count, 1)
        if 'sgc_sale_contract_id' in invoice._fields:
            second = self.env['account.move'].create({
                'move_type': 'out_invoice',
                'partner_id': buyer.id,
                'sgc_sale_contract_id': contract.id,
                'invoice_date': fields.Date.today(),
                'invoice_line_ids': [(0, 0, {
                    'name': 'Fee 2', 'quantity': 1.0, 'price_unit': 50.0,
                })],
            })
            # invoice_ids is a non-stored compute: a new move does not invert
            # into it inside the same transaction (a form reload does).
            contract.invalidate_recordset(['invoice_ids', 'invoice_count'])
            self.assertIn(second, contract.invoice_ids)
            self.assertEqual(contract.invoice_count, 2)
