from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class AccountMove(models.Model):
    _inherit = 'account.move'

    manual_property_id = fields.Many2one(
        'property.details', string='Unit (manual link)', tracking=True,
        index='btree_not_null',
        help='Attach this invoice to a unit by hand. Only for invoices the system '
             'cannot detect: no sale contract or tenancy is attached. If a contract '
             'exists, fix the contract instead - its unit is the source of truth. '
             'The manual link wins over the derived unit until cleared.')

    # Echo of the linked unit's project so the link is always shown as the
    # Project + Unit pair - the pair, not the bare unit number, is the identity
    # of a unit (the same number 302 exists in four different projects here).
    manual_project_id = fields.Many2one(
        'property.project', string='Linked project',
        compute='_compute_manual_property_pair',
        help='The project of the manually linked unit (read-only echo).')

    # True when no detection source exists, so the manual link may be used.
    manual_link_ready = fields.Boolean(
        compute='_compute_manual_link_state',
        help='Unit detection failed for this invoice: no sale contract and '
             'no tenancy is attached, so a manual link is allowed.')

    @api.depends('manual_property_id')
    def _compute_manual_property_pair(self):
        for move in self:
            move.manual_project_id = move.manual_property_id.project_id

    @api.depends('sold_id', 'tenancy_id', 'manual_property_id')
    def _compute_manual_link_state(self):
        for move in self:
            move.manual_link_ready = not (move.sold_id or move.tenancy_id)

    @api.constrains('manual_property_id')
    def _check_manual_property_is_fallback(self):
        for move in self:
            if move.manual_property_id and (move.sold_id or move.tenancy_id):
                raise ValidationError(_(
                    '%(move)s is already attributed through its %(source)s, so a '
                    'manual unit link is refused. Fix the %(source)s instead or '
                    'clear it first; the invoice unit follows the contract.',
                    move=move.display_name,
                    source=_('tenancy') if move.tenancy_id else _('sale contract')))

    @api.depends('manual_property_id')
    def _compute_property_unit_links(self):
        super()._compute_property_unit_links()
        for move in self.filtered('manual_property_id'):
            move.project_id = move.manual_property_id.project_id
            move.property_id = move.manual_property_id
