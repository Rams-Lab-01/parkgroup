from odoo import api, fields, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    manual_property_id = fields.Many2one(
        'property.details', string='Unit (manual link)', tracking=True,
        index='btree_not_null',
        help='Attach this invoice to a unit by hand. It wins over the unit derived from the '
             'sale contract or tenancy; clear it to go back to the derived unit.')

    @api.depends('manual_property_id')
    def _compute_property_unit_links(self):
        super()._compute_property_unit_links()
        for move in self.filtered('manual_property_id'):
            move.property_id = move.manual_property_id
            move.project_id = move.manual_property_id.project_id
