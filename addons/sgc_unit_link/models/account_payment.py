from odoo import api, fields, models


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    manual_property_id = fields.Many2one(
        'property.details', string='Unit (manual link)', tracking=True,
        index='btree_not_null',
        help='Attach this payment to a unit by hand. It wins over the unit derived from the '
             'invoices it settles; clear it to go back to the derived unit.')

    @api.depends('manual_property_id')
    def _compute_property_attribution(self):
        super()._compute_property_attribution()
        for payment in self.filtered('manual_property_id'):
            payment.property_id = payment.manual_property_id
            payment.project_id = payment.manual_property_id.project_id
