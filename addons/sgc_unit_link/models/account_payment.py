from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    manual_property_id = fields.Many2one(
        'property.details', string='Unit (manual link)', tracking=True,
        index='btree_not_null',
        help='Attach this payment to a unit by hand. Only for receipts the system '
             'cannot detect: none of the invoices it settles carries a unit yet. '
             'It wins over the derived unit until cleared.')

    # Echo of the linked unit's project; see account.move.manual_project_id for
    # why the link is always presented as the Project + Unit pair.
    manual_project_id = fields.Many2one(
        'property.project', string='Linked project',
        compute='_compute_manual_property_pair',
        help='The project of the manually linked unit (read-only echo).')

    manual_link_ready = fields.Boolean(
        compute='_compute_manual_property_pair',
        help='Unit detection failed: no invoice settled by this payment carries '
             'a unit yet (standalone receipt), so a manual link is allowed.')

    # Same reason as the escrow attribution: reconciled_invoice_ids is a cached
    # computed M2M that Odoo never refreshes after an unreconcile, so the gate
    # follows matched rows on both sides directly.
    def _settled_invoices_with_unit(self):
        """The invoices this payment settles that already carry a unit.

        An invoice carries a unit through its own pointer, or through the
        contract or tenancy it hangs on - the same three sources the escrow
        attribution derives from, so a manual link and the derived unit can
        never disagree about whether one is allowed.
        """
        return self.move_id._get_reconciled_invoices().filtered(
            lambda move: move.property_id
            or (move.sold_id and move.sold_id.property_id)
            or (move.tenancy_id and move.tenancy_id.property_id))

    @api.depends('manual_property_id',
                 'move_id.line_ids.matched_debit_ids.debit_move_id.move_id.property_id',
                 'move_id.line_ids.matched_debit_ids.credit_move_id.move_id.property_id',
                 'move_id.line_ids.matched_credit_ids.debit_move_id.move_id.property_id',
                 'move_id.line_ids.matched_credit_ids.credit_move_id.move_id.property_id')
    def _compute_manual_property_pair(self):
        for payment in self:
            payment.manual_link_ready = not payment._settled_invoices_with_unit()
            payment.manual_project_id = payment.manual_property_id.project_id

    @api.constrains('manual_property_id')
    def _check_manual_property_is_fallback(self):
        for payment in self:
            invoices = payment._settled_invoices_with_unit()
            if payment.manual_property_id and invoices:
                invoice = invoices[:1]
                unit = invoice.property_id or (invoice.sold_id and invoice.sold_id.property_id) \
                    or (invoice.tenancy_id and invoice.tenancy_id.property_id)
                raise ValidationError(_(
                    '%(payment)s already settles %(invoice)s, which carries a unit '
                    '(%(unit)s), so a manual unit link is refused. Fix the unit on '
                    'that invoice (or its contract) instead - a manual link here '
                    'would silently disagree with it.',
                    payment=payment.display_name,
                    invoice=invoice.display_name or '-',
                    unit=unit.display_name or '-'))

    @api.depends('manual_property_id')
    def _compute_property_attribution(self):
        super()._compute_property_attribution()
        for payment in self.filtered('manual_property_id'):
            payment.project_id = payment.manual_property_id.project_id
            payment.property_id = payment.manual_property_id
