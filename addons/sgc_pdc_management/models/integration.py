from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain

ZIP_MAX = 500


class SgcPdcReceiptMixin(models.AbstractModel):
    """Bulk receipt output for list views: one PDF per record in a ZIP, or one email per party."""
    _name = 'sgc.pdc.receipt.mixin'
    _description = 'PDC bulk receipt helpers'

    def action_download_receipts_zip(self):
        if not self:
            raise UserError(_('Select the records first.'))
        if len(self) > ZIP_MAX:
            raise UserError(_('Select at most %s records per download.', ZIP_MAX))
        return {'type': 'ir.actions.act_url', 'target': 'self',
                'url': '/sgc_pdc/receipts/zip?model=%s&ids=%s' % (self._name, ','.join(str(i) for i in self.ids))}

    def _sgc_email_receipts(self, template):
        """Queue the receipt to each party's registered email (never anyone else); report who was skipped."""
        sent = skipped = 0
        for rec in self:
            if not rec.partner_id.email:
                skipped += 1
                continue
            template.send_mail(rec.id, force_send=False, email_layout_xmlid='mail.mail_notification_light',
                               email_values={'email_to': False, 'recipient_ids': [(6, 0, rec.partner_id.ids)]})
            rec.message_post(body=_('Receipt emailed to %s.', rec.partner_id.email), subtype_xmlid='mail.mt_note')
            sent += 1
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'type': 'success' if not skipped else 'warning', 'sticky': bool(skipped),
            'title': _('Receipts queued'),
            'message': _('%(sent)s receipt(s) queued for email. %(skipped)s skipped: the party has no email.',
                         sent=sent, skipped=skipped)}}


class AccountPayment(models.Model):
    _name = 'account.payment'
    _inherit = ['account.payment', 'sgc.pdc.receipt.mixin']

    sgc_pdc_holding = fields.Boolean(
        string='PDC Holding Payment', readonly=True, copy=False, index=True,
        help='Posts a cheque in hand / issued into the PDC holding account. Its receivable or payable line '
             'settles invoices only when the cheque clears.')

    def action_email_receipts(self):
        return self._sgc_email_receipts(self.env.ref('account.mail_template_data_payment_receipt'))

    def _search(self, domain, *args, **kwargs):
        # Automatic matchers must not spend a cheque in hand (see AccountJournal below).
        if self.env.context.get('sgc_pdc_hide_holding'):
            domain = Domain(domain) & Domain('sgc_pdc_holding', '=', False)
        return super()._search(domain, *args, **kwargs)


def _hidden_super(cls, rec, method):
    """The parent's matcher run with cheques in hand hidden, or None when no installed module defines it."""
    return getattr(super(cls, rec.with_context(sgc_pdc_hide_holding=True)), method, None)


# The instalment cron offers the buyer's open credits to each new invoice; a cheque in hand is not one.
# Prod carries the matcher on sale.contract.installment (searches payments); the repo's newer copy of the
# property module has it on account.move (searches move lines). Both are covered; neither is required.
class SaleContractInstallmentAdvances(models.Model):
    _inherit = 'sale.contract.installment'

    def _apply_open_advances(self):
        parent = _hidden_super(SaleContractInstallmentAdvances, self, '_apply_open_advances')
        return parent() if parent else None


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _apply_open_advances(self):
        parent = _hidden_super(AccountMove, self, '_apply_open_advances')
        return parent() if parent else None


class AccountJournal(models.Model):
    _inherit = 'account.journal'

    def _unmatched_payment_lines(self, date_to):
        # sgc_payment_statement_reconcile turns unmatched payments into bank lines: a cheque in hand is not
        # in the bank yet. Its clearing entry is not a payment, so cleared cheques are matched by hand.
        parent = _hidden_super(AccountJournal, self, '_unmatched_payment_lines')
        return parent(date_to) if parent else self.env['account.move.line']


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    def _search(self, domain, *args, **kwargs):
        if self.env.context.get('sgc_pdc_hide_holding'):
            domain = Domain(domain) & (Domain('move_id.origin_payment_id', '=', False)
                                       | Domain('move_id.origin_payment_id.sgc_pdc_holding', '=', False))
        return super()._search(domain, *args, **kwargs)

    def reconcile(self):
        """A cheque in hand is not money: its receivable/payable line settles an invoice only through the
        cheque's own clearing (or its reversal on a bounce). Blocks the invoice "Add" button and any matcher."""
        if not self.env.context.get('sgc_pdc_settle'):
            held = self.filtered(lambda l: l.account_id.account_type in ('asset_receivable', 'liability_payable')
                                 and l.move_id.origin_payment_id.sgc_pdc_holding)
            if held:
                cheques = self.env['sgc.pdc.cheque'].sudo().search(
                    [('payment_id', 'in', held.move_id.origin_payment_id.ids), ('state', 'in', ('registered', 'deposited'))])
                if cheques:
                    raise UserError(_('%s is a cheque not yet cleared: it settles the invoice when it clears.',
                                      ', '.join(cheques.mapped('name'))))
        return super().reconcile()


class _PdcLinkMixin(models.AbstractModel):
    """Shared smart-button helpers for models a cheque can be linked to."""
    _name = 'sgc.pdc.link.mixin'
    _description = 'PDC link helpers'

    pdc_count = fields.Integer(string='Cheques', compute='_compute_pdc_count')

    def _pdc_link_field(self):
        raise NotImplementedError

    def _compute_pdc_count(self):
        field = self._pdc_link_field()
        counts = {}
        if self.ids:
            # sudo so users without cheque rights still open the contract form; only their own companies count
            groups = self.env['sgc.pdc.cheque'].sudo()._read_group(
                [(field, 'in', self.ids), ('company_id', 'in', self.env.companies.ids)], [field], ['__count'])
            counts = {rec.id: n for rec, n in groups}
        for rec in self:
            rec.pdc_count = counts.get(rec.id, 0)

    def action_view_pdc(self):
        self.ensure_one()
        field = self._pdc_link_field()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'sgc_pdc_management.action_sgc_pdc_cheque_all')
        action['domain'] = [(field, '=', self.id)]
        action['context'] = {'default_%s' % field: self.id}
        return action

    def action_register_pdc(self):
        self.ensure_one()
        field = self._pdc_link_field()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'sgc_pdc_management.action_sgc_pdc_cheque_all')
        action.update({'view_mode': 'form', 'views': [(False, 'form')], 'target': 'current',
                       'context': {'default_%s' % field: self.id}})
        return action


class SaleContractInstallment(models.Model):
    _name = 'sale.contract.installment'
    _inherit = ['sale.contract.installment', 'sgc.pdc.link.mixin']

    def _pdc_link_field(self):
        return 'installment_id'


class TenancyDetails(models.Model):
    _name = 'tenancy.details'
    _inherit = ['tenancy.details', 'sgc.pdc.link.mixin']

    def _pdc_link_field(self):
        return 'tenancy_id'


class RentInvoice(models.Model):
    _name = 'rent.invoice'
    _inherit = ['rent.invoice', 'sgc.pdc.link.mixin']

    def _pdc_link_field(self):
        return 'rent_invoice_id'


class SaleContract(models.Model):
    _name = 'sale.contract'
    _inherit = ['sale.contract', 'sgc.pdc.link.mixin']

    def _pdc_link_field(self):
        return 'sale_contract_id'


class ResPartner(models.Model):
    _name = 'res.partner'
    _inherit = ['res.partner', 'sgc.pdc.link.mixin']

    def _pdc_link_field(self):
        return 'partner_id'


class SaleContractGenerate(models.Model):
    _inherit = 'sale.contract'

    def action_generate_pdc(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Cheques from Instalments'),
            'res_model': 'sgc.pdc.generate.wizard', 'view_mode': 'form', 'target': 'new',
            'context': {'default_contract_id': self.id},
        }
