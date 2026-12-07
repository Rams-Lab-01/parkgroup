# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""R4 on the payment form, and the Journal Items tab."""

from odoo import api, fields, models


class AccountPaymentUnitContract(models.Model):
    # See the note in account_move.py: _name must be explicit.
    _name = 'account.payment'
    _inherit = ['account.payment', 'sgc.unit.contract.link']

    # The payment's entry lines; editable while the payment (so its entry) is draft.
    sgc_line_ids = fields.One2many(related='move_id.line_ids', readonly=False, string='Journal Items')

    # ------------------------------------------------------------------
    # Paid without bank reconciliation while the switch is off
    # ------------------------------------------------------------------
    def _sgc_paid_without_bank_rec(self):
        if not self.env['sgc.compliance.service']._gate('gate_payment_bank_rec'):
            self.filtered(lambda p: p.state == 'in_process').state = 'paid'

    @api.depends('reconciled_invoice_ids.payment_state', 'reconciled_bill_ids.payment_state',
                 'move_id.line_ids.amount_residual')
    def _compute_state(self):
        super()._compute_state()
        self._sgc_paid_without_bank_rec()

    def action_post(self):
        res = super().action_post()
        self._sgc_paid_without_bank_rec()
        return res

    @api.model_create_multi
    def create(self, vals_list):
        """A receipt created without touching the form still finds its unit."""
        records = super().create(vals_list)
        records._sgc_autofill_from_customer()
        # The link must govern the record's unit, whatever the caller passed.
        records._sgc_sync_contract_link()
        records.action_sgc_prepare_journal_items()
        return records

    def write(self, vals):
        lines = vals.pop('sgc_line_ids', None)
        if lines is not None:
            # One write on the entry, so it is checked once, as a whole (balanced);
            # the related field's own inverse would write, and check, line by line.
            self.move_id.write({'line_ids': lines})
        return super().write(vals)

    def action_sgc_prepare_journal_items(self):
        """Give a draft payment its draft entry now, so the Journal Items tab shows
        the accounts it will hit and they can be edited before posting. Odoo 19
        builds the entry only at posting; posting reuses a draft entry as is
        (the same path as a payment reset to draft)."""
        for pay in self.filtered(lambda p: p.state == 'draft' and not p.move_id and p.outstanding_account_id):
            pay.move_id = self.env['account.move'].create(pay._generate_move_vals())
