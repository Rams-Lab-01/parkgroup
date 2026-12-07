from odoo import models
from odoo.tools import float_is_zero


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    def _sgc_voucher_method(self):
        """Method printed on vouchers and receipts: PDC for post-dated cheques,
        otherwise Cash or Bank from the journal (not Odoo's 'Manual Payment')."""
        self.ensure_one()
        pdc = (('sgc_pdc_holding' in self._fields and self.sgc_pdc_holding)
               or 'PDC' in (self.journal_id.name or '').upper()
               or ('sgc.pdc.cheque' in self.env
                   and self.env['sgc.pdc.cheque'].sudo().search_count([('payment_id', '=', self.id)])))
        if pdc:
            return 'PDC'
        return {'cash': 'Cash', 'bank': 'Bank'}.get(self.journal_id.type) or self.payment_method_line_id.name or '-'

    def _sgc_receipt_data(self):
        """Everything the payment receipt prints, resolved once in Python.

        Path: payment -> reconciled invoices -> sale.contract.installment
        (invoice_id) -> contract -> unit/project. A payment that is not yet
        reconciled still prints, with the full amount shown as unallocated.
        """
        self.ensure_one()
        # Display-only lookups run as sudo: an accountant who may print a payment may not hold property-module access.
        Installment = self.env['sale.contract.installment'].sudo()
        pay_lines = self.move_id.line_ids.filtered(
            lambda line: line.account_id.account_type in ('asset_receivable', 'liability_payable'))

        allocated = {}  # counterpart move -> amount in payment currency
        for part in pay_lines.matched_debit_ids | pay_lines.matched_credit_ids:
            if part.debit_move_id in pay_lines:
                move, amount = part.credit_move_id.move_id, part.debit_amount_currency
            else:
                move, amount = part.debit_move_id.move_id, part.credit_amount_currency
            allocated[move] = allocated.get(move, 0.0) + amount

        rows = []
        for move, paid in allocated.items():
            inst = Installment.search([('invoice_id', '=', move.id)], limit=1)
            rows.append({
                'move': move,
                'inst': inst,
                'paid': paid,
                'due': inst.due_date or move.invoice_date_due,
                'amount': inst.amount or move.amount_total,
                'balance': move.amount_residual,
            })
        rows.sort(key=lambda r: (r['inst'].sequence if r['inst'] else 10 ** 9, r['move'].name or ''))

        contract = next((r['inst'].contract_id for r in rows if r['inst']), self.env['sale.contract'].sudo())
        if not contract and self.property_id:
            contract = self.env['sale.contract'].sudo().search(
                [('property_id', '=', self.property_id.id), ('state', '!=', 'cancelled')],
                order='id desc', limit=1)
        plan = contract.installment_ids.sorted('sequence')
        for row in rows:
            row['pos'] = plan.ids.index(row['inst'].id) + 1 if row['inst'] in plan else 0

        prop = (self.property_id or contract.property_id).sudo()
        unallocated = self.amount - sum(allocated.values())
        pdc = (self.env['sgc.pdc.cheque'].sudo().search([('payment_id', '=', self.id)], limit=1)
               if 'sgc.pdc.cheque' in self.env else False)
        company = self.company_id.sudo()
        cp = company.partner_id
        party, bank = self.partner_id, self.partner_bank_id
        return {
            # unit/contract-linked -> real-estate receipt; anything else (vendors, other income) -> generic voucher
            'is_unit': bool(contract or prop),
            'party_address': ', '.join(p for p in (party.street, party.street2, party.city, party.country_id.name) if p),
            'party_bank': ' | '.join(p for p in (bank.bank_id.name, bank.acc_number) if p),
            # the stock "Your logo" placeholder is not a logo: print the name only
            'logo': company.logo if company.logo != company._get_logo() else False,
            'address': ', '.join(p for p in (cp.street, cp.street2, cp.city, cp.country_id.name) if p),
            'contact': ' | '.join(p for p in (cp.phone and 'Tel: %s' % cp.phone, cp.email, cp.website) if p),
            'rows': rows,
            'contract': contract,
            'plan_count': len(plan),
            'next_inst': plan.filtered(lambda i: i.state not in ('paid', 'cancelled'))[:1],
            'property': prop,
            'project': (self.project_id or prop.project_id).sudo(),
            'unallocated': 0.0 if float_is_zero(unallocated, precision_rounding=self.currency_id.rounding) else unallocated,
            'pdc': pdc,
        }
