# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
import base64
import re
from datetime import date

from odoo.tests.common import HttpCase, tagged


@tagged('post_install', '-at_install')
class TestOffplanRegistrationPortal(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.state_du = cls.env['res.country.state'].search(
            [('code', '=', 'DU'), ('country_id.code', '=', 'AE')], limit=1)
        cls.buyer = cls.env['res.partner'].create({
            'name': 'Portal Buyer', 'email': 'portal.buyer@example.com'})
        cls.other = cls.env['res.partner'].create({
            'name': 'Other Buyer', 'email': 'other.buyer@example.com'})
        portal_group = cls.env.ref('base.group_portal')
        cls.buyer_user = cls.env['res.users'].create({
            'name': 'Portal Buyer User', 'login': 'portal_buyer_opr',
            'password': 'TestPass123', 'partner_id': cls.buyer.id,
            'group_ids': [(6, 0, [portal_group.id])],
        })
        cls.other_user = cls.env['res.users'].create({
            'name': 'Other Portal User', 'login': 'portal_other_opr',
            'password': 'TestPass123', 'partner_id': cls.other.id,
            'group_ids': [(6, 0, [portal_group.id])],
        })
        cls.project = cls.env['property.project'].create({'name': 'Portal Project', 'city': 'Dubai'})
        cls.unit = cls.env['property.details'].create({
            'name': 'Portal Unit', 'project_id': cls.project.id, 'city': 'Dubai',
            'listing_category': 'offplan_sale', 'sale_price': 1000000.0})
        # Issued + portal visible (downloadable).
        cls.contract = cls.env['sale.contract'].create({
            'property_id': cls.unit.id, 'buyer_id': cls.buyer.id,
            'sale_price': 1000000.0, 'contract_date': date(2026, 1, 1)})
        cls.contract.write({
            'offplan_reg_status': 'issued',
            'offplan_reg_portal_visible': True,
            'offplan_reg_certificate_no': 'OQ-PORTAL-1',
            'offplan_reg_issue_date': date(2026, 3, 1),
            'offplan_reg_certificate': base64.b64encode(b'%PDF-1.4 portal test'),
            'offplan_reg_certificate_filename': 'oqood.pdf',
        })
        # Submitted (not yet downloadable) - for the request flow.
        cls.contract2 = cls.env['sale.contract'].create({
            'property_id': cls.unit.id, 'buyer_id': cls.buyer.id,
            'sale_price': 1000000.0, 'contract_date': date(2026, 1, 1)})
        cls.contract2.write({
            'offplan_reg_status': 'submitted',
            'offplan_reg_submitted_on': '2026-03-01 00:00:00',
        })

    def test_download_as_owner(self):
        self.authenticate('portal_buyer_opr', 'TestPass123')
        res = self.url_open(
            '/my/contract/sale/%s/offplan-registration/download' % self.contract.id)
        self.assertEqual(res.status_code, 200)

    def test_download_denied_for_other(self):
        self.authenticate('portal_other_opr', 'TestPass123')
        res = self.url_open(
            '/my/contract/sale/%s/offplan-registration/download' % self.contract.id)
        self.assertEqual(res.status_code, 404)

    def test_request_creates_share_log(self):
        self.authenticate('portal_buyer_opr', 'TestPass123')
        page = self.url_open('/my/contract/sale/%s' % self.contract2.id, timeout=30)
        body = page.text if hasattr(page, 'text') else page.content.decode()
        token_match = re.search(r'name="csrf_token"\s+value="([^"]+)"', body)
        self.assertTrue(
            token_match, 'no csrf token on the portal contract page; body=%r' % body[:300])
        self.url_open(
            '/my/contract/sale/%s/offplan-registration/request' % self.contract2.id,
            data={'csrf_token': token_match.group(1)}, timeout=30)
        log = self.env['offplan.registration.share.log'].search([
            ('contract_id', '=', self.contract2.id),
            ('request_source', '=', 'portal')])
        self.assertTrue(log, 'A portal request must create a share log entry')
