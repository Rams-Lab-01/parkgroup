# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""R4 on the invoice form."""

from odoo import api, models


class AccountMoveUnitContract(models.Model):
    # _name must be explicit: with an _inherit list and no _name, Odoo would
    # build a *new* model called account.move.unit.contract instead of
    # extending account.move with the mixin's fields.
    _name = 'account.move'
    _inherit = ['account.move', 'sgc.unit.contract.link']

    @api.model_create_multi
    def create(self, vals_list):
        """An invoice created without touching the form still finds its unit."""
        records = super().create(vals_list)
        records._sgc_autofill_from_customer()
        # The link must govern the record's unit, whatever the caller passed.
        records._sgc_sync_contract_link()
        return records
