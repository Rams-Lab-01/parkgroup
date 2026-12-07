from odoo import models


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _get_name_invoice_report(self):
        # invoices, credit notes and bills all print on the Park Group standard (same as the vouchers)
        return 'sgc_payment_receipt.report_invoice_document'

    def _sgc_invoice_data(self):
        """Everything the invoice print needs, resolved once in Python."""
        self.ensure_one()
        company = self.company_id.sudo()
        cp = company.partner_id
        partner = self.partner_id
        rows, n = [], 0
        for line in self.invoice_line_ids.sorted(lambda l: (l.sequence, l.id)):
            if not line.display_type or line.display_type == 'product':
                n += 1
            # a few documents copied from PGRE have an empty price but a real posted amount:
            # print the posted amount so the lines always add up to the total
            amount = line.price_subtotal or abs(line.amount_currency)
            unit = line.price_unit or (amount / line.quantity if line.quantity else amount)
            rows.append({'line': line, 'no': n if line.display_type in (False, 'product') else False,
                         'amount': amount, 'unit': unit})
        products = self.invoice_line_ids.filtered(lambda l: l.display_type in (False, 'product'))
        widget = self.sudo().invoice_payments_widget
        # owner rule: "Tax" only when the document carries VAT; never "Simplified"
        vat = 'Tax ' if (products.tax_ids or self.amount_tax) else ''
        title = {'out_invoice': vat + 'Invoice', 'out_refund': vat + 'Credit Note',
                 'in_invoice': 'Vendor Bill', 'in_refund': 'Vendor Credit Note'}.get(self.move_type, 'Invoice')
        return {
            'title': title,
            'no_label': 'Credit Note No.' if 'refund' in self.move_type else (
                'Bill No.' if self.move_type == 'in_invoice' else 'Invoice No.'),
            'is_bill': self.move_type in ('in_invoice', 'in_refund'),
            'logo': company.logo if company.logo != company._get_logo() else False,
            'address': ', '.join(p for p in (cp.street, cp.street2, cp.city, cp.country_id.name) if p),
            'contact': ' | '.join(p for p in (cp.phone and 'Tel: %s' % cp.phone, cp.email, cp.website) if p),
            'party_address': ', '.join(p for p in (partner.street, partner.street2, partner.city,
                                                   partner.state_id.name, partner.country_id.name) if p),
            'party_vat': self.commercial_partner_id.vat,
            'property': self['property_id'] if 'property_id' in self._fields else False,
            'contract': self['sold_id'] if 'sold_id' in self._fields else False,
            'tenancy': self['tenancy_id'] if 'tenancy_id' in self._fields else False,
            'rows': rows,
            'has_tax': bool(products.tax_ids),
            'show_vat_total': bool(products.tax_ids or self.amount_tax),
            'has_discount': any(products.mapped('discount')),
            'payments': [p for p in ((widget or {}).get('content') or []) if not p.get('is_exchange')],
            # placeholder accounts (TEMP-...-PENDING-...) never print: owner 7 Dec 2026
            'bank': self.partner_bank_id if self.move_type == 'out_invoice' and not any(
                w in (self.partner_bank_id.acc_number or '').upper() for w in ('TEMP', 'PENDING')) else False,
        }
