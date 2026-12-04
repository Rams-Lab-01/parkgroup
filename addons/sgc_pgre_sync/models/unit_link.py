from odoo import api, fields, models


class PgreLegacyUnit(models.AbstractModel):
    """The unit a record carries in the legacy database, kept beside the local one.

    The local Unit is derived from the invoice a payment settles (or the contract
    of an invoice), so a payment applied to another unit shows that unit. Keeping
    the legacy unit separately makes the difference visible instead of silent.
    """
    _name = 'pgre.legacy.unit'
    _description = 'Legacy unit mixin'

    pgre_property_id = fields.Many2one(
        'property.details', string='Unit (legacy)', index=True, copy=False, readonly=True,
        help='Unit recorded on this record in the legacy database.')
    pgre_unit_differs = fields.Boolean(
        string='Unit differs from legacy', compute='_compute_pgre_unit_differs', store=True)

    @api.depends('property_id', 'pgre_property_id')
    def _compute_pgre_unit_differs(self):
        for rec in self:
            rec.pgre_unit_differs = bool(rec.pgre_property_id and rec.property_id != rec.pgre_property_id)


class AccountPayment(models.Model):
    _name = 'account.payment'
    _inherit = ['account.payment', 'pgre.legacy.unit']

    def _payment_attribution_fallback(self):
        """Show the legacy unit when the payment settles nothing that has one.

        The sync fills blank units from PGRE, but the visible unit is a derived
        field owned by sgc_escrow: writing it directly is undone by the next
        recompute, so the mirrored unit is offered as the derivation fallback.
        """
        self.ensure_one()
        return self.pgre_property_id


class AccountMove(models.Model):
    _name = 'account.move'
    _inherit = ['account.move', 'pgre.legacy.unit']


class SaleContract(models.Model):
    _inherit = 'sale.contract'

    pgre_contract_no = fields.Char(
        string='PGRE Contract No.', index=True, copy=False,
        help='The contract number of this sale in PGRE (pgre.odoo.com), e.g. OC/2026/0083.')
