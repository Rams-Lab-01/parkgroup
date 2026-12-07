# -*- coding: utf-8 -*-
"""Bank-reconciliation switch: off = a posted payment is Paid at once;
on = Odoo standard, a bank receipt stays In Process until it is reconciled."""

from odoo.tests import tagged

from .common import SgcComplianceCase


@tagged('post_install', '-at_install')
class TestPaymentBankRecGate(SgcComplianceCase):

    def _post_receipt(self):
        pay = self.env['account.payment'].create({
            'payment_type': 'inbound', 'partner_type': 'customer', 'amount': 100.0,
            'partner_id': self.env['res.partner'].create({'name': 'SGC Bank Rec Buyer'}).id,
            'journal_id': self.journal.id})
        pay.action_post()
        return pay

    def test_switch_off_marks_paid_and_switch_on_restores_in_process(self):
        service = self.env['sgc.compliance.service']
        service._set_gate('gate_payment_bank_rec', True)
        pay = self._post_receipt()
        standard = pay.state                      # in_process when the outstanding account is reconcilable
        service._set_gate('gate_payment_bank_rec', False)
        self.assertEqual(self._post_receipt().state, 'paid')
        pay._compute_state()
        self.assertEqual(pay.state, 'paid')
        service._set_gate('gate_payment_bank_rec', True)
        pay._compute_state()
        self.assertEqual(pay.state, standard)
