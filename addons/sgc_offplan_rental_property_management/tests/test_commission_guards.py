# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Guards on commission lines: no reset after billing, no silent deletion,
and vendor corrections restricted to Finance once the line is approved."""

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install', 'commission_guards')
class TestCommissionGuards(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['property.project'].create({'name': 'Commission Project'})
        cls.unit = cls.env['property.details'].create({
            'name': 'CP-01',
            'property_code': 'CP-01',
            'project_id': cls.project.id,
        })
        cls.buyer = cls.env['res.partner'].create({'name': 'Commission Buyer'})
        cls.vendor = cls.env['res.partner'].create({'name': 'Commission Vendor'})
        cls.other_vendor = cls.env['res.partner'].create({'name': 'Other Vendor'})
        cls.contract = cls.env['sale.contract'].create({
            'property_id': cls.unit.id,
            'buyer_id': cls.buyer.id,
            'sale_price': 1000000.0,
            'currency_id': cls.env.company.currency_id.id,
        })
        cls.line = cls.env['property.commission.line'].create({
            'contract_id': cls.contract.id,
            'partner_id': cls.vendor.id,
            'category': 'external',
            'role': 'broker',
            'commission_percentage': 2.0,
        })

    def _bill(self):
        return self.env['account.move'].create({
            'move_type': 'in_invoice',
            'partner_id': self.vendor.id,
        })

    def _user_with_groups(self, login, xmlids):
        groups = [self.env.ref(x).id for x in xmlids]
        field = 'group_ids' if 'group_ids' in self.env['res.users']._fields else 'groups_id'
        return self.env['res.users'].create({
            'name': login,
            'login': login,
            field: [(6, 0, groups)],
        })

    def test_approved_line_cannot_be_reset_once_billed(self):
        self.line.write({'state': 'approved'})
        self.line.bill_id = self._bill()
        with self.assertRaises(UserError):
            self.line.write({'state': 'draft'})

    def test_line_with_bill_cannot_be_deleted(self):
        self.line.bill_id = self._bill()
        with self.assertRaises(UserError):
            self.line.unlink()

    def test_vendor_override_is_finance_only_once_approved(self):
        self.line.write({'state': 'approved'})
        sales = self._user_with_groups(
            'commission_sales_guard',
            ['base.group_user',
             'sgc_offplan_rental_property_management.property_rental_officer'])
        with self.assertRaises(UserError):
            self.line.with_user(sales).write({'partner_id': self.other_vendor.id})
        finance = self._user_with_groups(
            'commission_finance_guard',
            ['base.group_user',
             'sgc_offplan_rental_property_management.property_rental_officer',
             'account.group_account_manager'])
        self.line.with_user(finance).write({'partner_id': self.other_vendor.id})
        self.assertEqual(self.line.partner_id, self.other_vendor)
