import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError


def cheque_numbers(first, count):
    """'000123' x3 -> ['000123', '000124', '000125']: the trailing digits run on, padding kept."""
    match = re.match(r'^(.*?)(\d+)$', (first or '').strip())
    if not match:
        raise UserError(_('The first cheque number must end in digits, e.g. 000123.'))
    prefix, digits = match.groups()
    return ['%s%0*d' % (prefix, len(digits), int(digits) + i) for i in range(count)]


class SgcPdcGenerateWizard(models.TransientModel):
    """One cheque per instalment of a sale contract, numbered in sequence, in one batch."""
    _name = 'sgc.pdc.generate.wizard'
    _description = 'Generate cheques from instalments'

    contract_id = fields.Many2one('sale.contract', string='Sale Contract', required=True)
    batch_id = fields.Many2one('sgc.pdc.batch', string='Add to Batch')
    company_id = fields.Many2one('res.company', compute='_compute_company_id',
                                 help='Company that carries the receivable (the invoicing legal entity).')
    partner_id = fields.Many2one(related='contract_id.buyer_id', string='Buyer')
    installment_ids = fields.Many2many(
        'sale.contract.installment', string='Instalments',
        domain="[('contract_id', '=', contract_id), ('state', 'not in', ('paid', 'cancelled'))]")
    first_cheque_number = fields.Char(string='First Cheque No.', required=True)
    bank_name = fields.Char(string='Drawee Bank')
    journal_id = fields.Many2one(
        'account.journal', string='Bank Journal',
        domain="[('type', 'in', ('bank', 'cash')), ('company_id', '=', company_id)]")
    received_date = fields.Date(string='Received On', required=True, default=fields.Date.context_today)
    register_now = fields.Boolean(string='Register as In Hand', default=True)
    total_amount = fields.Monetary(compute='_compute_total', currency_field='currency_id')
    currency_id = fields.Many2one(related='contract_id.company_id.currency_id')

    @api.depends('contract_id', 'installment_ids')
    def _compute_company_id(self):
        Cheque = self.env['sgc.pdc.cheque']
        for wiz in self:
            inst = wiz.installment_ids[:1] or wiz.contract_id.installment_ids[:1]
            wiz.company_id = Cheque._receivable_company(inst) if inst else wiz.contract_id.company_id

    @api.depends('installment_ids')
    def _compute_total(self):
        for wiz in self:
            wiz.total_amount = sum(wiz._amount(i) for i in wiz.installment_ids)

    def _taken(self, contract):
        """Instalments that already have a live cheque."""
        return self.env['sgc.pdc.cheque'].search([
            ('installment_id.contract_id', '=', contract.id),
            ('state', 'not in', ('cancelled', 'bounced', 'returned'))]).installment_id

    @api.onchange('contract_id')
    def _onchange_contract_id(self):
        """Default: every open instalment that has no live cheque yet."""
        taken = self._taken(self.contract_id)
        self.installment_ids = self.contract_id.installment_ids.filtered(
            lambda i: i.state not in ('paid', 'cancelled') and i not in taken)
        if self.batch_id:
            self.bank_name = self.bank_name or self.batch_id.bank_name
            self.journal_id = self.journal_id or self.batch_id.journal_id

    @staticmethod
    def _amount(inst):
        inv = inst.invoice_id
        return inv.amount_residual if inv and inv.state == 'posted' else inst.amount

    def action_generate(self):
        self.ensure_one()
        contract = self.contract_id
        # the screen filters are not trusted: check everything again here
        insts = self.installment_ids.filtered(lambda i: self._amount(i) > 0)   # numbers go to real cheques only
        insts = insts.sorted(lambda i: (i.due_date or fields.Date.today(), i.sequence, i.id))
        if not insts:
            raise UserError(_('Select at least one instalment with an amount to pay.'))
        problems = [
            (self.env._('not on contract %s', contract.name), insts.filtered(lambda i: i.contract_id != contract)),
            (self.env._('paid or cancelled'), insts.filtered(lambda i: i.state in ('paid', 'cancelled'))),
            (self.env._('no due date'), insts.filtered(lambda i: not i.due_date)),
            (self.env._('already have a cheque'), insts & self._taken(contract)),
        ]
        for label, bad in problems:
            if bad:
                raise UserError(_('These instalments are %(why)s: %(names)s', why=label, names=', '.join(bad.mapped('name'))))
        Cheque = self.env['sgc.pdc.cheque']
        companies = {Cheque._receivable_company(i) for i in insts}
        if len(companies) > 1:
            raise UserError(_('These instalments are billed by more than one company; generate them separately.'))
        company = companies.pop()
        if self.batch_id and (self.batch_id.partner_id != contract.buyer_id or self.batch_id.company_id != company
                              or self.batch_id.direction != 'inbound' or self.batch_id.pgre_id):
            raise UserError(_('Batch %s is not an Odoo receipt batch of this buyer and company.', self.batch_id.name))
        if self.journal_id and self.journal_id.company_id != company:
            raise UserError(_('Pick a bank journal of %s.', company.name))
        batch = self.batch_id or self.env['sgc.pdc.batch'].create({
            'direction': 'inbound', 'partner_id': contract.buyer_id.id,
            'company_id': company.id,
            'currency_id': insts[0].currency_id.id or self.env.company.currency_id.id,
            'journal_id': self.journal_id.id, 'bank_name': self.bank_name,
            'received_date': self.received_date, 'sale_contract_id': contract.id,
            'property_id': contract.property_id.id,
        })
        vals = []
        for inst, number in zip(insts, cheque_numbers(self.first_cheque_number, len(insts))):
            amount = self._amount(inst)
            inv = inst.invoice_id if inst.invoice_id.state == 'posted' else self.env['account.move']
            vals.append({
                'direction': 'inbound', 'batch_id': batch.id, 'partner_id': contract.buyer_id.id,
                'company_id': batch.company_id.id, 'currency_id': batch.currency_id.id,
                'cheque_number': number, 'bank_name': self.bank_name, 'journal_id': self.journal_id.id,
                'received_date': self.received_date, 'cheque_date': inst.due_date, 'amount': amount,
                'installment_id': inst.id, 'sale_contract_id': contract.id,
                'property_id': contract.property_id.id, 'invoice_id': inv.id,
                'memo': _('%(contract)s - %(inst)s', contract=contract.name, inst=inst.name),
            })
        cheques = self.env['sgc.pdc.cheque'].create(vals)
        if self.register_now:
            cheques.action_register()
        return batch._get_records_action()
