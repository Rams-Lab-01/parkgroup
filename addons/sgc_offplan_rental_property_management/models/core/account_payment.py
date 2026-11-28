# -*- coding: utf-8 -*-

import logging

from odoo import models, api

from .sale_contract_installment import SOON_STATES

_logger = logging.getLogger(__name__)

#: Per database, off unless set to 'True' (the module serves several tenants).
SETTLE_PARAM = 'sgc_offplan.settle_installments_on_payment'
PAID = ('paid', 'in_payment', 'reversed')


class AccountPaymentRegister(models.TransientModel):
    _inherit = 'account.payment.register'

    def _post_payments(self, to_process, edit_mode=False):
        # A receipt registered from an invoice already says what it pays; the
        # wizard reconciles it right after posting.
        return super(AccountPaymentRegister, self.with_context(skip_installment_settle=True))             ._post_payments(to_process, edit_mode=edit_mode)


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    def action_post(self):
        res = super().action_post()
        if self.env.context.get('skip_installment_settle')                 or self.env['ir.config_parameter'].sudo().get_param(SETTLE_PARAM) != 'True':
            return res
        for payment in self.filtered(lambda p: p.payment_type == 'inbound'
                                     and p.partner_type == 'customer' and not p.invoice_ids):
            try:
                with self.env.cr.savepoint():
                    payment._settle_installments()
            except Exception:
                # The receipt itself must post; unapplied, it stays an open
                # advance that the 5-day job applies later.
                _logger.exception('Installment settlement failed for payment %s', payment.id)
        return res

    def _open_receivable(self):
        return self.move_id.line_ids.filtered(
            lambda l: l.account_id.account_type == 'asset_receivable' and not l.reconciled)

    def _installment_contract(self):
        """The one live contract this receipt belongs to: the contract of its
        unit when it carries one, otherwise the buyer's only contract."""
        partner = self.partner_id
        domain = [('state', 'in', SOON_STATES),
                  '|', ('buyer_id', '=', partner.id), ('joint_buyer_id', '=', partner.id)]
        unit = 'manual_property_id' in self._fields and self.manual_property_id
        unit = unit or ('property_id' in self._fields and self.property_id)
        if unit:
            domain.append(('property_id', '=', unit.id))
        contracts = self.env['sale.contract'].search(domain)
        if not contracts:
            # joint-name contact ("A / B") is no contract's buyer, but the
            # invoices billed to it name their contract
            contracts = self.env['account.move'].search([
                ('partner_id', '=', partner.id), ('move_type', '=', 'out_invoice'),
                ('state', '=', 'posted'), ('sold_id', '!=', False),
            ]).sold_id.filtered(lambda c: c.state in SOON_STATES and (not unit or c.property_id == unit))
        return contracts if len(contracts) == 1 else contracts.browse()

    def _apply_to(self, invoice):
        """Reconcile what is left of this receipt with the invoice; True while
        money is left."""
        recv = self._open_receivable()
        if recv:
            inv_recv = invoice.line_ids.filtered(
                lambda l: l.account_id in recv.account_id and not l.reconciled)
            if inv_recv:
                (recv | inv_recv).reconcile()
        return bool(self._open_receivable())

    def _settle_installments(self):
        """Apply this receipt to its contract the way Odoo invoices it.

        1. Invoices already raised for the contract, oldest due date first.
        2. Money left raises the next installments it pays in full, invoiced
           on the receipt date (a full or early payment) instead of 5 days
           before they fall due. Installments already past due without an
           invoice are migrated rows and are never back-billed here.
        Any remainder stays an open advance for the 5-day job.
        """
        self.ensure_one()
        contract = self._installment_contract()
        # The contract's own company is not compared: contracts sit under the
        # parent company while a project's invoices and receipts are booked in
        # its own company. Invoices are matched in the receipt's company below.
        if not contract or not self._open_receivable()                 or contract.currency_id != self.currency_id:
            return
        lines = self.env['sale.contract.installment'].search(
            [('contract_id', '=', contract.id), ('state', '!=', 'cancelled')], order='due_date, id')
        invoices = self.env['account.move'].search([
            ('sold_id', '=', contract.id), ('move_type', '=', 'out_invoice'),
            ('state', '=', 'posted'), ('payment_state', 'not in', PAID),
            ('company_id', '=', self.company_id.id)])
        invoices |= lines.invoice_id.filtered(
            lambda m: m.state == 'posted' and m.payment_state not in PAID
            and m.company_id == self.company_id)
        for invoice in invoices.sorted(lambda m: (m.invoice_date_due or m.date, m.id)):
            if not self._apply_to(invoice):
                return
        for line in lines.filtered(lambda l: (not l.invoice_id or l.invoice_id.state == 'cancel')
                                   and l.due_date and l.due_date >= self.date):
            left = -sum(self._open_receivable().mapped('amount_residual'))
            if left + 0.005 < line.amount:
                return
            line.with_company(self.company_id)._generate_invoices(post=True, invoice_date=self.date)
            if not self._apply_to(line.invoice_id):
                return

    def action_view_sale_contract(self):
        self.ensure_one()
        if not self.invoice_ids:
            return {'type': 'ir.actions.act_window_close'}
        first_inv = self.invoice_ids[0]
        if first_inv.sold_id:
            return {
                'name': 'Sale Contract',
                'type': 'ir.actions.act_window',
                'res_model': 'sale.contract',
                'view_mode': 'form',
                'res_id': first_inv.sold_id.id,
                'target': 'current',
            }
        return {'type': 'ir.actions.act_window_close'}

    def action_view_tenancy(self):
        self.ensure_one()
        if not self.invoice_ids:
            return {'type': 'ir.actions.act_window_close'}
        first_inv = self.invoice_ids[0]
        if first_inv.tenancy_id:
            return {
                'name': 'Tenancy',
                'type': 'ir.actions.act_window',
                'res_model': 'tenancy.details',
                'view_mode': 'form',
                'res_id': first_inv.tenancy_id.id,
                'target': 'current',
            }
        return {'type': 'ir.actions.act_window_close'}
