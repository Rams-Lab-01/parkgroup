from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError


class UnitLinkWizard(models.TransientModel):
    _name = 'unit.link.wizard'
    _description = 'Link invoices and payments to a unit'

    project_id = fields.Many2one('property.project', string='Project')
    property_id = fields.Many2one(
        'property.details', string='Unit',
        domain="[('project_id', '=', project_id)]",
        help="A unit is unique as the Project + Unit pair: the same unit number "
             "exists in several projects. Lock the project first, then pick the "
             "unit of that project.")
    invoice_ids = fields.Many2many(
        'account.move', 'unit_link_wizard_move_rel', 'wizard_id', 'move_id', string='Invoices',
        domain=[('move_type', 'in', ('out_invoice', 'out_refund')), ('state', '=', 'posted')])
    payment_ids = fields.Many2many(
        'account.payment', 'unit_link_wizard_payment_rel', 'wizard_id', 'payment_id', string='Payments',
        domain=[('payment_type', '=', 'inbound'), ('state', 'in', ('in_process', 'paid'))])

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        model, ids = self.env.context.get('active_model'), self.env.context.get('active_ids') or []
        if model == 'account.move':
            res['invoice_ids'] = [Command.set(ids)]
        elif model == 'account.payment':
            res['payment_ids'] = [Command.set(ids)]
        elif model == 'property.details' and len(ids) == 1:
            unit = self.env['property.details'].browse(ids[0])
            res['property_id'] = unit.id
            res['project_id'] = unit.project_id.id  # no unit without its project
        return res

    def _records(self):
        self.ensure_one()
        if not (self.invoice_ids or self.payment_ids):
            raise UserError(_('Pick at least one invoice or payment.'))
        return [self.invoice_ids, self.payment_ids]  # two models, so no recordset union

    def _guard_fallback_only(self):
        """Manual links exist only where detection failed; raise listing the refusals."""
        self.ensure_one()
        blocked_moves = self.invoice_ids.filtered(
            lambda m: m.sold_id or m.tenancy_id)
        # The live lookup, not reconciled_invoice_ids: that M2O is a cached
        # compute Odoo never refreshes after an unreconcile, so it can miss a
        # block and leave the raw constraint error as the only feedback.
        blocked_payments = self.payment_ids.filtered(
            lambda p: p._settled_invoices_with_unit())
        blocked_move_names = list(blocked_moves.mapped('display_name'))[:5]
        blocked_payment_names = list(blocked_payments.mapped('display_name'))[:5]
        names = ', '.join(blocked_move_names + blocked_payment_names)
        if names:
            raise UserError(_(
                'Manual unit links are only for records the system cannot detect: '
                'these already carry a unit through their contract, tenancy or the '
                'invoices they settle: %(names)s. Fix the source record instead; a '
                'manual link there would silently disagree with it.', names=names))

    def _done(self, message):
        return {'type': 'ir.actions.client', 'tag': 'display_notification',
                'params': {'title': _('Unit link'), 'message': message, 'type': 'success',
                           'next': {'type': 'ir.actions.act_window_close'}}}

    def action_link(self):
        """Attach the picked invoices and payments to the unit; the change is logged in each chatter."""
        records = self._records()
        if not self.project_id:
            raise UserError(_('Pick the project first - a unit number alone is not unique across projects.'))
        if not self.property_id:
            raise UserError(_('Pick the unit to link to.'))
        if self.property_id.project_id != self.project_id:
            raise UserError(_('%(unit)s belongs to project %(unit_project)s, not %(picked)s.',
                              unit=self.property_id.display_name,
                              unit_project=self.property_id.project_id.display_name,
                              picked=self.project_id.display_name))
        self._guard_fallback_only()
        for recs in records:
            recs.write({'manual_property_id': self.property_id.id})
        return self._done(_('%(n)s record(s) linked to %(project)s / %(unit)s.',
                            n=sum(map(len, records)), project=self.project_id.display_name,
                            unit=self.property_id.display_name))

    def action_unlink(self):
        """Remove the manual link: each record goes back to the unit derived from its contract or invoices."""
        records = self._records()
        for recs in records:
            recs.write({'manual_property_id': False})
        return self._done(_('Manual link removed from %(n)s record(s).', n=sum(map(len, records))))
