# -*- coding: utf-8 -*-
from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install')
class TestPortalSpaPage(HttpCase):

    def test_sign_page_shows_the_contract_not_template_code(self):
        developer = self.env['res.partner'].create({'name': 'Portal Test Developer', 'is_company': True})
        buyer = self.env['res.partner'].create({'name': 'Portal Test Buyer'})
        project = self.env['property.project'].create({'name': 'Portal Test Project', 'code': 'PTP'})
        unit = self.env['property.details'].create({
            'name': 'PTP-101', 'property_code': 'PTP-101', 'project_id': project.id,
            'owner_id': developer.id, 'property_type': 'residential', 'unit_type': '2br',
            'price': 1000000.0, 'sale_price': 1000000.0, 'sale_lease': 'sale',
            'currency_id': self.env.company.currency_id.id, 'state': 'available',
        })
        contract = self.env['sale.contract'].create({
            'property_id': unit.id, 'buyer_id': buyer.id, 'seller_id': developer.id,
            'sale_price': 1000000.0, 'currency_id': self.env.company.currency_id.id,
            'state': 'spa_issued',
        })
        res = self.url_open(contract._spa_sign_url())
        self.assertEqual(res.status_code, 200)
        self.assertNotIn('{{', res.text)
        self.assertIn(contract.name, res.text)
        self.assertIn('PTP-101', res.text)
