from odoo import _, api, fields, models
from odoo.exceptions import UserError


class SgcPdcDeposit(models.Model):
    """Deposit slip: received cheques taken to the bank together, with a printable slip."""
    _name = 'sgc.pdc.deposit'
    _description = 'PDC Deposit Slip'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char(string='Reference', copy=False, readonly=True, default='New', index=True)
    company_id = fields.Many2one('res.company', string='Company', required=True, index=True,
                                 default=lambda self: self.env.company)
    journal_id = fields.Many2one(
        'account.journal', string='Bank', required=True, check_company=True, tracking=True,
        domain="[('type', '=', 'bank'), ('company_id', '=', company_id)]")
    bank_account_id = fields.Many2one(related='journal_id.bank_account_id', string='Bank Account')
    currency_id = fields.Many2one('res.currency', compute='_compute_currency_id')
    date = fields.Date(string='Deposit Date', required=True, default=fields.Date.context_today, tracking=True)
    user_id = fields.Many2one('res.users', string='Deposited By', default=lambda self: self.env.user)
    cheque_ids = fields.One2many('sgc.pdc.cheque', 'deposit_id', string='Cheques')
    cheque_count = fields.Integer(string='Number of Cheques', compute='_compute_totals')
    total_amount = fields.Monetary(string='Total', compute='_compute_totals', currency_field='currency_id')
    state = fields.Selection([('draft', 'Draft'), ('done', 'Deposited'), ('cancel', 'Cancelled')],
                             string='Status', default='draft', required=True, copy=False, tracking=True)
    notes = fields.Text(string='Notes')

    @api.depends('journal_id', 'company_id')
    def _compute_currency_id(self):
        for slip in self:
            slip.currency_id = slip.journal_id.currency_id or slip.company_id.currency_id

    @api.depends('cheque_ids.amount')
    def _compute_totals(self):
        for slip in self:
            slip.cheque_count = len(slip.cheque_ids)
            slip.total_amount = sum(slip.cheque_ids.mapped('amount'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('sgc.pdc.deposit') or 'New'
        return super().create(vals_list)

    def unlink(self):
        if self.filtered(lambda s: s.state == 'done'):
            raise UserError(_('Cancel the deposit slip before deleting it.'))
        return super().unlink()

    def action_confirm(self):
        for slip in self:
            cheques = slip.cheque_ids
            if not cheques:
                raise UserError(_('Add the cheques to deposit first.'))
            wrong = cheques.filtered(lambda c: c.direction != 'inbound' or c.state != 'registered'
                                     or c.currency_id != slip.currency_id)
            if wrong:
                raise UserError(_('Only received cheques in hand, in %(cur)s, can be deposited: %(names)s',
                                  cur=slip.currency_id.name, names=', '.join(wrong.mapped('name'))))
            cheques.filtered(lambda c: c.journal_id != slip.journal_id).journal_id = slip.journal_id
            cheques.action_deposit(slip.date)
            slip.state = 'done'

    def action_clear_all(self):
        self.cheque_ids.filtered(lambda c: c.state == 'deposited').action_clear()

    def action_cancel(self):
        for slip in self:
            if slip.cheque_ids.filtered(lambda c: c.state not in ('registered', 'deposited')):
                raise UserError(_('Some cheques on %s are already cleared or bounced.', slip.name))
            slip.cheque_ids.filtered(lambda c: c.state == 'deposited')._wf().write(
                {'state': 'registered', 'deposit_date': False})
            slip.cheque_ids.write({'deposit_id': False})
            slip.state = 'cancel'

    def action_draft(self):
        self.filtered(lambda s: s.state == 'cancel').state = 'draft'

    def action_print(self):
        return self.env.ref('sgc_pdc_management.action_report_pdc_deposit').report_action(self)

    @api.model
    def _create_from_cheques(self, cheques):
        """Deposit slip for the selected received cheques in hand (list action)."""
        cheques = cheques.filtered(lambda c: c.direction == 'inbound' and c.state == 'registered'
                                   and not c.deposit_id and not c.pgre_id)
        if not cheques:
            raise UserError(_('Select received cheques that are in hand.'))
        if len(cheques.company_id) > 1:
            raise UserError(_('Select the cheques of one company at a time.'))
        journal = cheques.journal_id.filtered(lambda j: j.type == 'bank')[:1] or self.env['account.journal'].search(
            [('type', '=', 'bank'), ('company_id', '=', cheques.company_id.id)], limit=1)
        slip = self.create({'company_id': cheques.company_id.id, 'journal_id': journal.id,
                            'cheque_ids': [(6, 0, cheques.ids)]})
        return slip._get_records_action()
