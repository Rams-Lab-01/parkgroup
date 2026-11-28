# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""``sgc.compliance.case`` - the audit row for every gate decision.

Written for a shadow block, a hard block, and an override. The override rows
are what the monthly "overrides granted" report is built from.
"""

from odoo import _, api, fields, models


class SgcComplianceCase(models.Model):
    _name = 'sgc.compliance.case'
    _description = 'Compliance gate decision record'
    _inherit = ['mail.thread']
    _order = 'id desc'
    _rec_name = 'name'

    name = fields.Char(
        string='Reference',
        required=True,
        readonly=True,
        copy=False,
        default=lambda self: _('New'),
    )
    model = fields.Char(
        string='Model',
        required=True,
        readonly=True,
        index=True,
    )
    res_id = fields.Integer(
        string='Record ID',
        readonly=True,
        index=True,
    )
    record_ref = fields.Char(
        string='Record',
        compute='_compute_record_ref',
    )
    action = fields.Char(
        string='Attempted Action',
        required=True,
        readonly=True,
    )
    outcome = fields.Selection(
        selection=[
            ('shadow_blocked', 'Shadow Blocked'),
            ('blocked', 'Blocked'),
            ('overridden', 'Overridden'),
            ('allowed', 'Allowed'),
        ],
        string='Outcome',
        required=True,
        readonly=True,
        index=True,
    )
    blockers = fields.Text(
        string='Unmet Conditions',
        readonly=True,
    )
    reason = fields.Text(
        string='Override Reason',
        readonly=True,
    )
    user_id = fields.Many2one(
        'res.users',
        string='Decided By',
        readonly=True,
        default=lambda self: self.env.uid,
    )
    role = fields.Selection(
        selection=[
            ('fm', 'Finance Manager'),
            ('gcfo', 'Group CFO'),
            ('ceo', 'CEO'),
            ('authorised', 'Administrator'),
        ],
        string='Authority',
        readonly=True,
        help='The approval authority the decision maker held.',
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        readonly=True,
        default=lambda self: self.env.company,
    )
    date = fields.Datetime(
        string='Date',
        readonly=True,
        default=fields.Datetime.now,
        index=True,
    )

    _name_sequence = 'sgc.compliance.case'

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code(self._name_sequence) or _('New')
        return super().create(vals_list)

    @api.depends('model', 'res_id')
    def _compute_record_ref(self):
        for case in self:
            name = False
            if case.model and case.res_id:
                try:
                    record = self.env[case.model].browse(case.res_id)
                    name = record.display_name if record.exists() else False
                except Exception:  # noqa: BLE001 - a deleted or renamed model must not break the list
                    name = False
            case.record_ref = name or '%s,%s' % (case.model or '', case.res_id or '')
