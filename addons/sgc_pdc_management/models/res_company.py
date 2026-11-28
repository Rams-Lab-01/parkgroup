from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    pdc_receivable_account_id = fields.Many2one(
        'account.account', string='PDC Receivable Account',
        help='Holding account for cheques received and not yet cleared. When set, registering a received '
             'cheque posts it here (debit) against the customer, and clearing moves it to the bank.')
    pdc_payable_account_id = fields.Many2one(
        'account.account', string='PDC Payable Account',
        help='Holding account for cheques issued and not yet presented. When set, registering an issued '
             'cheque posts it here (credit) against the vendor, and clearing moves it out of the bank.')
    pdc_cheque_offset_top = fields.Float(
        string='Cheque Print Top Offset (mm)',
        help='Moves every printed field down (positive) or up (negative) to fit the cheque leaf of your bank.')
    pdc_cheque_offset_left = fields.Float(
        string='Cheque Print Left Offset (mm)',
        help='Moves every printed field right (positive) or left (negative).')
    pdc_cheque_ac_payee = fields.Boolean(string='Print "A/C Payee Only" Crossing', default=True)
