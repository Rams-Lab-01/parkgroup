# -*- coding: utf-8 -*-
from odoo import api, fields, models, _


class IntercompanySettlementWizard(models.TransientModel):
    _name = 'intercompany.settlement.wizard'
    _description = 'Intercompany Settlement Wizard'
    _transient = True

    document_id = fields.Many2one(
        'intercompany.document', required=True,
    )
    side = fields.Selection(
        [('origin', 'Origin'), ('counterpart', 'Counterpart')],
        required=True, default='counterpart',
    )
    currency_id = fields.Many2one(
        'res.currency', related='document_id.currency_id',
    )
    amount = fields.Monetary(
        currency_field='currency_id', required=True,
    )
    date = fields.Date(
        required=True, default=fields.Date.context_today,
    )
    note = fields.Text()

    def action_confirm(self):
        self.ensure_one()
        if self.side == 'origin':
            self.document_id.action_register_origin_receipt(
                self.amount, self.date,
            )
        else:
            self.document_id.action_register_counterpart_payment(
                self.amount, self.date,
            )
        return {'type': 'ir.actions.act_window_close'}