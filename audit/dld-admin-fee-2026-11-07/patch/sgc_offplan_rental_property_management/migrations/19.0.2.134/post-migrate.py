# Fee lines (sale.contract.fee). Every existing contract came from PGRE, which still raises its fee
# invoices: switch Odoo's own fee invoicing off for them and list their posted fee invoices instead.
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    cr.execute("UPDATE sale_contract SET fee_auto = false")
    env = api.Environment(cr, SUPERUSER_ID, {})
    env['sale.contract'].search([('property_id', '!=', False), ('state', 'not in', ('cancelled', 'refunded'))])._sgc_link_fee_invoices()
