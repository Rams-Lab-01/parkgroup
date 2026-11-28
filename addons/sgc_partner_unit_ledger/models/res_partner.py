from odoo import _, api, fields, models


LEDGER_GROUP = 'account.group_account_invoice'


class ResPartner(models.Model):
    _inherit = 'res.partner'

    unit_summary_ids = fields.One2many('partner.unit.summary', 'partner_id', string='Units', readonly=True,
                                       groups=LEDGER_GROUP)
    unit_item_ids = fields.One2many('partner.unit.item', 'partner_id', string='Open items', readonly=True,
                                    domain=[('reconciled', '=', False)], groups=LEDGER_GROUP)
    ledger_currency_id = fields.Many2one('res.currency', compute='_compute_ledger', groups=LEDGER_GROUP)
    ledger_unit_count = fields.Integer(string='Units', compute='_compute_ledger', groups=LEDGER_GROUP)
    ledger_net = fields.Monetary(string='Net balance', currency_field='ledger_currency_id', compute='_compute_ledger',
                                 groups=LEDGER_GROUP,
                                 help='Open invoices minus unallocated receipts over all the customer\'s units.')

    @api.depends_context('uid')
    def _compute_ledger(self):
        Summary = self.env['partner.unit.summary']
        units = {}  # one unit can have a row per company: count the units, not the rows
        for partner, _unit in Summary._read_group([('partner_id', 'in', self.ids), ('property_id', '!=', False)],
                                                  ['partner_id', 'property_id']):
            units[partner] = units.get(partner, 0) + 1
        nets = dict(Summary._read_group([('partner_id', 'in', self.ids)], ['partner_id'], ['net:sum']))
        currency = self.env.company.currency_id
        for partner in self:
            partner.ledger_currency_id = currency
            partner.ledger_unit_count = units.get(partner, 0)
            partner.ledger_net = nets.get(partner, 0.0)

    def action_view_ledger_units(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('sgc_partner_unit_ledger.action_partner_unit_summary')
        action['name'] = _('Units of %s', self.display_name)
        action['domain'] = [('partner_id', '=', self.id), ('property_id', '!=', False)]
        return action

    def action_view_ledger_items(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('sgc_partner_unit_ledger.action_partner_unit_item')
        action['name'] = _('Ledger of %s', self.display_name)
        action['domain'] = [('partner_id', '=', self.id)]
        action['context'] = {'search_default_open': 1, 'search_default_group_unit': 1}
        return action
