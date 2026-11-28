# -*- coding: utf-8 -*-
# Copyright 2025 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.

"""Governed sale-contract cancellation wizard.

Every cancellation of a ``sale.contract`` from the UI must carry an operator
reason. The header buttons open this transient wizard, which collects the
reason and delegates the actual state change to
``sale.contract._apply_cancellation`` -- the single executor that logs the
reason on the contract chatter BEFORE changing the status and releasing the
unit.
"""

from odoo import api, fields, models, _
from odoo.exceptions import UserError


class SaleContractCancelWizard(models.TransientModel):
    _name = 'sale.contract.cancel.wizard'
    _description = 'Sale Contract Cancellation Reason Wizard'

    contract_id = fields.Many2one(
        'sale.contract', string='Sale Contract', required=True, readonly=True,
    )
    contract_name = fields.Char(related='contract_id.name', readonly=True)
    contract_state = fields.Selection(
        related='contract_id.state', readonly=True,
    )
    new_state = fields.Char(
        string='Outcome', default='cancelled', readonly=True,
        help='Terminal status the contract will move to: cancelled or refunded.',
    )
    outcome_label = fields.Char(
        string='Action', compute='_compute_outcome_label', readonly=True,
    )
    reason = fields.Text(
        string='Cancellation Reason', required=True,
        help='State the business justification. This is required and is logged '
             'on the contract before the cancellation is applied.',
    )

    @api.depends('new_state')
    def _compute_outcome_label(self):
        labels = {'cancelled': _('Cancel'), 'refunded': _('Cancel & Refund')}
        for wizard in self:
            wizard.outcome_label = labels.get(wizard.new_state, wizard.new_state)

    def action_confirm(self):
        self.ensure_one()
        reason = (self.reason or '').strip()
        if not reason:
            raise UserError(_('A cancellation reason is required.'))
        self.contract_id._apply_cancellation(reason, self.new_state or 'cancelled')
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Sale contract updated'),
                'message': _('%s was cancelled and the reason was logged.',
                             self.contract_name or ''),
                'type': 'success',
                'sticky': False,
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }
