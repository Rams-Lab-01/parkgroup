from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError


class UnitLinkWizard(models.TransientModel):
    _name = 'unit.link.wizard'
    _description = 'Link invoices and payments to a unit'

    property_id = fields.Many2one('property.details', string='Unit')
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
            res['property_id'] = ids[0]
        return res

    def _records(self):
        self.ensure_one()
        if not (self.invoice_ids or self.payment_ids):
            raise UserError(_('Pick at least one invoice or payment.'))
        return [self.invoice_ids, self.payment_ids]  # two models, so no recordset union

    def _done(self, message):
        return {'type': 'ir.actions.client', 'tag': 'display_notification',
                'params': {'title': _('Unit link'), 'message': message, 'type': 'success',
                           'next': {'type': 'ir.actions.act_window_close'}}}

    def action_link(self):
        """Attach the picked invoices and payments to the unit; the change is logged in each chatter."""
        records = self._records()
        if not self.property_id:
            raise UserError(_('Pick the unit to link to.'))
        for recs in records:
            recs.write({'manual_property_id': self.property_id.id})
        return self._done(_('%(n)s record(s) linked to %(unit)s.', n=sum(map(len, records)), unit=self.property_id.display_name))

    def action_unlink(self):
        """Remove the manual link: each record goes back to the unit derived from its contract or invoices."""
        records = self._records()
        for recs in records:
            recs.write({'manual_property_id': False})
        return self._done(_('Manual link removed from %(n)s record(s).', n=sum(map(len, records))))
