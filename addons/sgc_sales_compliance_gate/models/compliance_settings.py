# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""``sgc.compliance.settings`` - the switches that control the gates.

Two levels of control, both editable from *Compliance > Settings*:

``enforcement_mode`` is the master switch: ``off`` evaluates nothing, ``shadow``
records what *would* be blocked without stopping anything, ``enforce`` stops it.

``gate_<name>`` switches individual rules while enforcement is on, so a rule can
be softened without turning the whole module off. This matters during rollout:
the collection rules are the ones that need running dry, while the VAT rule is
a tax fact and should normally stay enforced.

KYC acceptance
--------------
While ``gate_kyc_accepted`` is off, a submitted KYC application counts as
sufficient - the customer may transact, but the application is not yet approved.
That is the "soft" state for a rollout in progress: onboarding is not held up
while the compliance team works through the queue, and the parties that still
need attention are visible in the partner state and the exception report.
"""

from odoo import _, api, fields, models

GATES = [
    ('gate_kyc_accepted', 'Require KYC to be approved', 'contract_gate'),
    ('gate_kyc_screening', 'Require sanctions screening to be cleared', 'contract_gate'),
    ('gate_kyc_risk', 'Require the AML risk assessment to be approved', 'contract_gate'),
    ('gate_kyc_customer', 'Require the buyer to be a registered customer', 'contract_gate'),
    ('gate_spa_kyc', 'Require KYC and screening before the SPA is issued', 'spa_gate'),
    ('gate_commission_kyc', 'Require customer and agent KYC for commission', 'commission_gate'),
    ('gate_commission_collection', 'Require the proven-collection percentage', 'commission_gate'),
    ('gate_commission_vat', 'Require the VAT rule on commission bills', 'vat_gate'),
    ('gate_payment_bank_rec', 'Require bank reconciliation before a payment is Paid', 'payment_gate'),
]

ALL_GATES = [g[0] for g in GATES]


class SgcComplianceSettings(models.TransientModel):
    _name = 'sgc.compliance.settings'
    _description = 'Sales compliance gate settings'

    enforcement_mode = fields.Selection(
        selection=[
            ('off', 'Off - evaluate nothing'),
            ('shadow', 'Shadow - record what would be blocked, allow it'),
            ('enforce', 'Enforce - stop the transaction'),
        ],
        string='Enforcement mode',
        default=lambda self: self.env['sgc.compliance.service']._mode(),
        help='The master switch for every gate in this module.',
    )
    gate_kyc_accepted = fields.Boolean(
        string='Require KYC to be approved',
        default=lambda self: self.env['sgc.compliance.service']._gate('gate_kyc_accepted'),
        help='Off means a merely submitted KYC is enough to transact. '
             'Use this while onboarding a new flow.',
    )
    gate_kyc_screening = fields.Boolean(
        string='Require sanctions screening to be cleared',
        default=lambda self: self.env['sgc.compliance.service']._gate('gate_kyc_screening'),
    )
    gate_kyc_risk = fields.Boolean(
        string='Require the AML risk assessment to be approved',
        default=lambda self: self.env['sgc.compliance.service']._gate('gate_kyc_risk'),
    )
    gate_kyc_customer = fields.Boolean(
        string='Require the buyer to be a registered customer',
        default=lambda self: self.env['sgc.compliance.service']._gate('gate_kyc_customer'),
    )
    gate_spa_kyc = fields.Boolean(
        string='Require KYC and screening before the SPA is issued',
        default=lambda self: self.env['sgc.compliance.service']._gate('gate_spa_kyc'),
    )
    gate_commission_kyc = fields.Boolean(
        string='Require customer and agent KYC for commission',
        default=lambda self: self.env['sgc.compliance.service']._gate('gate_commission_kyc'),
    )
    gate_commission_collection = fields.Boolean(
        string='Require the proven-collection percentage',
        default=lambda self: self.env['sgc.compliance.service']._gate('gate_commission_collection'),
    )
    gate_commission_vat = fields.Boolean(
        string='Require the VAT rule on commission bills',
        default=lambda self: self.env['sgc.compliance.service']._gate('gate_commission_vat'),
        help='A tax fact rather than a commercial decision, so there is no override.',
    )
    gate_payment_bank_rec = fields.Boolean(
        string='Require bank reconciliation before a payment is Paid',
        default=lambda self: self.env['sgc.compliance.service']._gate('gate_payment_bank_rec'),
        help='Off: a posted payment is Paid at once (reconciliation not in use yet). '
             'On: Odoo standard - a bank payment stays In Process until it is matched '
             'to the bank statement.',
    )

    note_no_override = fields.Text(
        string='',
        compute='_compute_note_no_override',
    )

    @api.depends('gate_commission_vat')
    def _compute_note_no_override(self):
        for record in self:
            record.note_no_override = '' if record.gate_commission_vat else _(
                'The VAT rule is currently switched off. A bill may then be raised with the '
                'wrong tax. It cannot be overridden, so switch it back on once the beneficiaries '
                'carry a valid TRN.'
            )

    def action_apply(self):
        """Write the settings to the system parameters and refresh the states."""
        self.ensure_one()
        service = self.env['sgc.compliance.service']
        service._set_mode(self.enforcement_mode)
        bank_rec_was = service._gate('gate_payment_bank_rec')
        for name, _label, _group in GATES:
            service._set_gate(name, bool(self[name]))
        # The stored compliance states cannot depend on a system parameter, so
        # they have to be refreshed by hand or the screens would keep showing
        # the answers from before the switch was flipped.
        service.refresh_compliance_states()
        # Payment states follow the bank-reconciliation switch, only when it flips:
        # off -> the In Process payments become Paid; on -> Paid ones are rechecked.
        # ponytail: switching on rechecks every Paid payment (slow on a big DB), narrow it if that hurts
        if bool(self.gate_payment_bank_rec) != bank_rec_was:
            self.env['account.payment'].search(
                [('state', '=', 'paid' if self.gate_payment_bank_rec else 'in_process')])._compute_state()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Compliance settings applied'),
                'message': _('Enforcement is now "%s".') % dict(
                    self._fields['enforcement_mode'].selection)[self.enforcement_mode],
                'type': 'success',
                'sticky': False,
            },
        }