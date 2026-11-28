from odoo import _, api, fields, models
from odoo.exceptions import UserError

OPEN = ('registered', 'deposited')
CLOSED = ('cleared', 'cancelled', 'returned')


class SgcPdcBatch(models.Model):
    """A set of cheques handed over together (e.g. one cheque per instalment of a contract)."""
    _name = 'sgc.pdc.batch'
    _description = 'PDC Batch'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'sgc.pdc.receipt.mixin']
    _order = 'id desc'
    _check_company_auto = True

    _pgre_id_unique = models.UniqueIndex('(pgre_id) WHERE pgre_id <> 0')

    name = fields.Char(string='Reference', copy=False, readonly=True, default='New', index=True)
    direction = fields.Selection(
        [('inbound', 'Received'), ('outbound', 'Issued')], string='Direction', required=True,
        default='inbound', tracking=True)
    partner_id = fields.Many2one('res.partner', string='Party', required=True, tracking=True)
    company_id = fields.Many2one('res.company', string='Company', required=True, index=True,
                                 default=lambda self: self.env.company)
    currency_id = fields.Many2one('res.currency', string='Currency', required=True,
                                  default=lambda self: self.env.company.currency_id)
    journal_id = fields.Many2one(
        'account.journal', string='Bank Journal', check_company=True,
        domain="[('type', 'in', ('bank', 'cash')), ('company_id', '=', company_id)]")
    bank_name = fields.Char(string='Drawee Bank')
    received_date = fields.Date(string='Received / Issued On', default=fields.Date.context_today)
    user_id = fields.Many2one('res.users', string='Responsible', default=lambda self: self.env.user)
    sale_contract_id = fields.Many2one('sale.contract', string='Sale Contract', index=True)
    property_id = fields.Many2one('property.details', string='Property')
    cheque_ids = fields.One2many('sgc.pdc.cheque', 'batch_id', string='Cheques')
    cheque_count = fields.Integer(string='Number of Cheques', compute='_compute_totals')
    total_amount = fields.Monetary(string='Total', compute='_compute_totals', currency_field='currency_id')
    cleared_amount = fields.Monetary(string='Cleared', compute='_compute_totals', currency_field='currency_id')
    open_amount = fields.Monetary(string='In Hand / Deposited', compute='_compute_totals',
                                  currency_field='currency_id')
    state = fields.Selection(
        [('draft', 'Draft'), ('open', 'Open'), ('done', 'Done')], string='Status',
        compute='_compute_state', store=True, tracking=True)
    memo = fields.Char(string='Memo / Purpose')
    notes = fields.Text(string='Notes')
    pgre_id = fields.Integer(string='PGRE Batch ID', readonly=True, copy=False, index=True)

    @api.depends('cheque_ids.amount', 'cheque_ids.state')
    def _compute_totals(self):
        for batch in self:
            cheques = batch.cheque_ids.filtered(lambda c: c.state != 'cancelled')
            batch.cheque_count = len(cheques)
            batch.total_amount = sum(cheques.mapped('amount'))
            batch.cleared_amount = sum(cheques.filtered(lambda c: c.state == 'cleared').mapped('amount'))
            batch.open_amount = sum(cheques.filtered(lambda c: c.state in OPEN).mapped('amount'))

    @api.depends('cheque_ids.state')
    def _compute_state(self):
        for batch in self:
            states = set(batch.cheque_ids.mapped('state'))
            if not states or states == {'draft'}:
                batch.state = 'draft'
            elif states <= set(CLOSED):
                batch.state = 'done'
            else:
                batch.state = 'open'

    @api.onchange('sale_contract_id')
    def _onchange_sale_contract_id(self):
        contract = self.sale_contract_id
        if contract:
            self.partner_id = contract.buyer_id
            self.property_id = contract.property_id
            self.company_id = contract.company_id or self.company_id
            self.direction = 'inbound'

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('sgc.pdc.batch') or 'New'
        return super().create(vals_list)

    def unlink(self):
        if self.cheque_ids.filtered(lambda c: c.state not in ('draft', 'cancelled')):
            raise UserError(_('A batch with registered cheques cannot be deleted.'))
        self.cheque_ids.unlink()
        return super().unlink()

    def action_register_all(self):
        self.cheque_ids.filtered(lambda c: c.state == 'draft').action_register()

    def action_generate_from_installments(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Cheques from Instalments'),
            'res_model': 'sgc.pdc.generate.wizard', 'view_mode': 'form', 'target': 'new',
            'context': {'default_batch_id': self.id, 'default_contract_id': self.sale_contract_id.id},
        }

    def action_view_cheques(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('sgc_pdc_management.action_sgc_pdc_cheque_all')
        action['domain'] = [('batch_id', '=', self.id)]
        action['context'] = {'default_batch_id': self.id}
        return action

    def action_print_acknowledgement(self):
        return self.env.ref('sgc_pdc_management.action_report_pdc_batch').report_action(self)

    def action_print_receipts(self):
        return self.env.ref('sgc_pdc_management.action_report_pdc_receipt').report_action(self.cheque_ids)

    def action_print_cheques(self):
        return self.cheque_ids.filtered(lambda c: c.state != 'cancelled').action_print_cheque()

    def action_email_receipts(self):
        return self.filtered(lambda b: b.state in ('open', 'done'))._sgc_email_receipts(
            self.env.ref('sgc_pdc_management.mail_template_pdc_batch'))
