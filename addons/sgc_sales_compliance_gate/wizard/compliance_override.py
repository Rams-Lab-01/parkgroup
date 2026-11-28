# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""``sgc.compliance.override.wizard`` - the warning dialog.

Shown when a gate is not met but the current user holds an approval authority
(the Finance Manager, the GCFO or the CEO). The dialog lists **every** unmet
condition, requires a reason, and requires the approver to acknowledge that
they are overriding. The override is then written to ``sgc.compliance.case``
and the originally attempted action is carried out.
"""

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class SgcComplianceOverrideWizard(models.TransientModel):
    _name = 'sgc.compliance.override.wizard'
    _description = 'Compliance override confirmation'

    model = fields.Char(string='Model', required=True, readonly=True)
    res_id = fields.Integer(string='Record ID', required=True, readonly=True)
    action = fields.Char(string='Attempted Action', required=True, readonly=True)
    label = fields.Char(string='Blocked Action', required=True, readonly=True)
    blockers = fields.Text(string='Unmet Conditions', required=True, readonly=True)
    reason = fields.Text(
        string='Reason for the Override',
        required=True,
    )
    acknowledge = fields.Boolean(
        string='I understand this is an override',
        required=True,
    )

    MIN_REASON_LENGTH = 10

    @api.model
    def open_for(self, model, res_id, action, label, blockers):
        """Build the action that opens this dialog."""
        return {
            'type': 'ir.actions.act_window',
            'name': _('Compliance Override'),
            'res_model': self._name,
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_model': model,
                'default_res_id': res_id,
                'default_action': action,
                'default_label': label,
                'default_blockers': '\n'.join('- ' + b for b in blockers),
            },
        }

    def action_confirm(self):
        """Record the override and carry out the attempted action."""
        self.ensure_one()
        service = self.env['sgc.compliance.service']
        if not service.can_override():
            raise UserError(_(
                'Only the Finance Manager, the Group CFO or the CEO may override a compliance gate.'
            ))
        if not self.acknowledge:
            raise UserError(_('You must acknowledge that this is an override.'))
        if len((self.reason or '').strip()) < self.MIN_REASON_LENGTH:
            raise UserError(_('Please give a reason of at least %s characters.') % self.MIN_REASON_LENGTH)

        case = service.record_case(
            self.model,
            self.res_id,
            self.action,
            'overridden',
            blockers=[b for b in (self.blockers or '').splitlines() if b.strip()],
            reason=self.reason,
        )

        target = self.env[self.model].browse(self.res_id)
        if not target.exists():
            raise UserError(_('The record this override applies to no longer exists.'))
        target.with_context(
            sgc_compliance_override_case_id=case.id,
        )._sgc_apply_override(case)

        return {'type': 'ir.actions.act_window_close'}
