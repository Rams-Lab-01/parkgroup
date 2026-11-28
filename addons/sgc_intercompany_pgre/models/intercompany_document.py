# -*- coding: utf-8 -*-
from odoo import fields, models


class IntercompanyDocument(models.Model):
    _inherit = 'intercompany.document'

    payment_id = fields.Many2one(
        'account.payment', string='Source Payment',
        ondelete='restrict', readonly=True, copy=False,
        help='The payment that triggered this agency receipt.',
    )
    invoice_id = fields.Many2one(
        'account.move', string='Customer Invoice',
        ondelete='restrict', readonly=True, copy=False,
        help='The customer invoice settled in the beneficiary company.',
    )
    agency_receipt = fields.Boolean(
        string='Agency Receipt', default=False, readonly=True, copy=False,
        help='True when this document was generated from a payment received by another group company.',
    )