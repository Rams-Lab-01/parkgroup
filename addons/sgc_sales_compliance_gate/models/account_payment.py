# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""R4 on the payment form."""

from odoo import api, models


class AccountPaymentUnitContract(models.Model):
    # See the note in account_move.py: _name must be explicit.
    _name = 'account.payment'
    _inherit = ['account.payment', 'sgc.unit.contract.link']

    @api.model_create_multi
    def create(self, vals_list):
        """A receipt created without touching the form still finds its unit."""
        records = super().create(vals_list)
        records._sgc_autofill_from_customer()
        # The link must govern the record's unit, whatever the caller passed.
        records._sgc_sync_contract_link()
        return records
