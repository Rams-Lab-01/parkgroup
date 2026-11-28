from odoo import fields, models

ACCOUNT_DOMAIN = "[('company_ids', 'in', company_id), ('account_type', 'in', %s), ('active', '=', True)]"


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    sgc_pdc_upcoming_days = fields.Integer(
        string='Upcoming alert (days before maturity)',
        config_parameter='sgc_pdc.upcoming_days', default=7)
    sgc_pdc_extra_notify_emails = fields.Char(
        string='Extra alert recipients',
        config_parameter='sgc_pdc.extra_notify_emails',
        help='Comma-separated email addresses that also receive upcoming / matured cheque emails '
             '(for example accounts@company.com).')
    pdc_receivable_account_id = fields.Many2one(
        related='company_id.pdc_receivable_account_id', readonly=False,
        domain=ACCOUNT_DOMAIN % "('asset_current', 'asset_receivable')")
    pdc_payable_account_id = fields.Many2one(
        related='company_id.pdc_payable_account_id', readonly=False,
        domain=ACCOUNT_DOMAIN % "('liability_current', 'liability_payable')")
    pdc_cheque_offset_top = fields.Float(related='company_id.pdc_cheque_offset_top', readonly=False)
    pdc_cheque_offset_left = fields.Float(related='company_id.pdc_cheque_offset_left', readonly=False)
    pdc_cheque_ac_payee = fields.Boolean(related='company_id.pdc_cheque_ac_payee', readonly=False)
