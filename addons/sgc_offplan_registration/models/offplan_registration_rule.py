# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Per-emirate off-plan registration rule.

One active row per Emirate (``res.country.state`` with the UAE country). The
rule carries the local brand of the registration (Oqood / DARI / SRERD), the
authority, the filing deadline counted from the SPA date, and the registration
fee percentage. It is manager-managed: an officer may only read it.
"""

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class OffplanRegistrationRule(models.Model):
    _name = 'offplan.registration.rule'
    _description = 'Off-Plan Registration Rule (per Emirate)'
    _order = 'sequence, emirate_id'
    _rec_name = 'display_name'

    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', string='Company',
        default=lambda self: self.env.company, index=True)

    emirate_id = fields.Many2one(
        'res.country.state', string='Emirate', required=True, index=True,
        domain="[('country_id.code', '=', 'AE')]",
        help='UAE emirate this rule applies to.')
    local_reg_name = fields.Char(
        string='Local Registration Name',
        help='Local brand of the registration, e.g. Oqood, DARI, SRERD.')
    local_certificate_name = fields.Char(
        string='Local Certificate Name',
        help='Name of the certificate the authority issues.')
    authority_name = fields.Char(string='Authority')
    system_name = fields.Char(
        string='Registration System / Portal',
        help='Name of the portal or system used to file, when it has one.')
    mandatory = fields.Boolean(
        string='Mandatory', default=True,
        help='When set, an off-plan sale in this emirate requires registration.')
    deadline_days = fields.Integer(
        string='Deadline (days from SPA)',
        help='Days from the SPA date to register. Leave 0/empty when the rule is '
             'not yet verified or has no fixed deadline.')
    fee_percentage = fields.Float(
        string='Fee %', digits=(5, 2),
        help='Registration fee as a percentage of the sale price.')
    legal_reference = fields.Char(string='Legal Reference')
    rule_verified = fields.Boolean(
        string='Rule Verified', default=False,
        help='Only a verified rule with a deadline produces a computed deadline; '
             'unverified rules raise an activity for the manager.')
    verified_by = fields.Many2one('res.users', string='Verified By', readonly=True)
    verified_on = fields.Date(string='Verified On', readonly=True)
    notes = fields.Text()

    display_name = fields.Char(compute='_compute_display_name', store=True)

    _unique_emirate = models.Constraint(
        'UNIQUE(emirate_id)',
        'Only one off-plan registration rule per emirate.',
    )

    @api.depends('emirate_id', 'local_reg_name')
    def _compute_display_name(self):
        for rule in self:
            emirate = rule.emirate_id.name or _('Emirate')
            if rule.local_reg_name:
                rule.display_name = '%s (%s)' % (rule.local_reg_name, emirate)
            else:
                rule.display_name = emirate

    @api.onchange('rule_verified')
    def _onchange_rule_verified(self):
        if self.rule_verified and not self.verified_on:
            self.verified_on = fields.Date.context_today(self)
            self.verified_by = self.env.user

    def write(self, vals):
        if vals.get('rule_verified') and 'verified_on' not in vals:
            vals = dict(vals, verified_on=fields.Date.context_today(self),
                        verified_by=self.env.user.id)
        return super().write(vals)

    @api.constrains('fee_percentage', 'deadline_days')
    def _check_numbers(self):
        for rule in self:
            if rule.fee_percentage < 0:
                raise ValidationError(_('The fee percentage cannot be negative.'))
            if rule.deadline_days is not None and rule.deadline_days < 0:
                raise ValidationError(_('The deadline cannot be negative.'))
