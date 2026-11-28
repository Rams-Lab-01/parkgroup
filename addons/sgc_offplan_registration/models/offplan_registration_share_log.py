# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Internal share log for off-plan registration certificates.

One row per customer-sharing event, whether staff-initiated ("Share
Certificate") or portal-initiated ("Request Certificate"). This is an internal
record; it is never exposed to the portal.
"""

from odoo import api, fields, models


class OffplanRegistrationShareLog(models.Model):
    _name = 'offplan.registration.share.log'
    _description = 'Off-Plan Registration Share Log'
    _order = 'requested_on desc, id desc'
    _rec_name = 'contract_id'

    contract_id = fields.Many2one(
        'sale.contract', string='Sale Contract',
        required=True, ondelete='cascade', index=True)
    partner_id = fields.Many2one('res.partner', string='Recipient Partner')
    request_source = fields.Selection(
        [('staff', 'Staff'), ('portal', 'Portal')],
        string='Request Source', default='staff', required=True)
    requested_on = fields.Datetime(
        string='Requested On', default=fields.Datetime.now, required=True)
    shared_on = fields.Datetime(string='Shared On')
    shared_by = fields.Many2one('res.users', string='Shared By')
    channel = fields.Selection(
        [('email', 'Email'), ('portal', 'Portal')],
        string='Channel', default='email')
    recipient = fields.Char(string='Recipient')
    status = fields.Selection(
        [('requested', 'Requested'), ('shared', 'Shared'), ('failed', 'Failed')],
        string='Status', default='requested', required=True)
    note = fields.Char(string='Note')

    company_id = fields.Many2one(
        'res.company', string='Company', related='contract_id.company_id',
        store=True, index=True)
    currency_id = fields.Many2one(
        'res.currency', related='contract_id.currency_id', store=True)
