# -*- coding: utf-8 -*-
from odoo import api, models, _


class SgcIntercompanyAgency(models.AbstractModel):
    _name = 'sgc.intercompany.agency'
    _description = 'Intercompany Agency Receipt Automation'

    @api.model
    def _member_for(self, group, company):
        return group.member_ids.filtered(
            lambda member: member.company_id == company,
        )[:1]

    @api.model
    def _general_journal(self, member, company):
        return (
            member.general_journal_id
            or self.env['account.journal'].search([
                ('company_id', '=', company.id),
                ('type', '=', 'general'),
            ], limit=1)
        )

    @api.model
    def _receivable_account(self, invoice):
        return invoice.line_ids.filtered(
            lambda line: line.account_id.account_type == 'asset_receivable',
        )[:1].account_id

    @api.model
    def _payment_is_open(self, payment):
        if not payment.move_id:
            return False
        customer_ar = payment.destination_account_id
        return bool(payment.move_id.line_ids.filtered(
            lambda line: (
                line.account_id == customer_ar and not line.reconciled
            ),
        ))

    @api.model
    def _find_group(self, company):
        member = self.env['intercompany.group.member'].search([
            ('company_id', '=', company.id),
        ], limit=1)
        return member.group_id

    @api.model
    def _open_invoices(self, payment, group):
        company_ids = group.member_ids.mapped('company_id').ids
        return self.env['account.move'].search([
            ('partner_id', '=', payment.partner_id.id),
            ('company_id', '!=', payment.company_id.id),
            ('company_id', 'in', company_ids),
            ('move_type', '=', 'out_invoice'),
            ('state', '=', 'posted'),
            ('payment_state', '!=', 'paid'),
        ])

    @api.model
    def _post_entry(self, company, journal, date, ref, lines):
        move = self.env['account.move'].with_company(company).create({
            'company_id': company.id,
            'journal_id': journal.id,
            'date': date,
            'ref': ref,
            'line_ids': [(0, 0, line) for line in lines],
        })
        move.action_post()
        return move

    @api.model
    def _create_from_payment(self, payment):
        if not payment.move_id or payment.move_id.state != 'posted':
            return
        if not self._payment_is_open(payment):
            return
        if self.env['intercompany.document'].search_count([
            ('payment_id', '=', payment.id),
        ]):
            return

        group = self._find_group(payment.company_id)
        if not group:
            return

        invoices = self._open_invoices(payment, group)
        tolerance = group.amount_tolerance or 1.0
        candidates = invoices.filtered(
            lambda invoice: abs(
                invoice.amount_total - payment.amount,
            ) <= tolerance
        )

        if not candidates:
            return
        if len(candidates) > 1:
            self.env['intercompany.exception'].create({
                'name': _('Multiple agency candidates for %s') % payment.display_name,
                'type': 'ambiguous_candidate',
                'severity': 'high',
                'state': 'open',
            })
            return

        return self._create_agency_receipt(payment, candidates[0], group)

    @api.model
    def _shadow_log(self, payment, group):
        """Log what would happen without posting."""
        if not self._payment_is_open(payment):
            return
        invoices = self._open_invoices(payment, group)
        tolerance = group.amount_tolerance or 1.0
        candidates = invoices.filtered(
            lambda invoice: abs(
                invoice.amount_total - payment.amount,
            ) <= tolerance
        )
        if len(candidates) == 1:
            return self.env['intercompany.shadow.log'].create({
                'payment_id': payment.id,
                'invoice_id': candidates[0].id,
                'group_id': group.id,
                'company_a_id': payment.company_id.id,
                'company_b_id': candidates[0].company_id.id,
                'currency_id': payment.currency_id.id,
                'amount': payment.amount,
                'status': 'proposed',
                'reason': _('Would create agency receipt'),
            })
        if len(candidates) > 1:
            return self.env['intercompany.shadow.log'].create({
                'payment_id': payment.id,
                'group_id': group.id,
                'company_a_id': payment.company_id.id,
                'currency_id': payment.currency_id.id,
                'amount': payment.amount,
                'status': 'skipped',
                'reason': _('Multiple candidates: %s') % len(candidates),
            })
        return

    @api.model
    def _general_journal(self, member, company):
        return (
            member.general_journal_id
            or self.env['account.journal'].search([
                ('company_id', '=', company.id),
                ('type', '=', 'general'),
            ], limit=1)
        )

    @api.model
    def _post_existing_document(self, doc):
        """Post the two-sided agency receipt for an existing document."""
        payment = doc.payment_id
        invoice = doc.invoice_id
        if not payment or not invoice:
            return
        if doc.origin_move_id or doc.counterpart_move_id:
            return

        company_a = payment.company_id
        company_b = invoice.company_id
        amount = doc.amount_total
        customer_ar_a = payment.destination_account_id
        customer_ar_b = self._receivable_account(invoice)
        payment_ar = payment.move_id.line_ids.filtered(
            lambda line: (
                line.account_id == customer_ar_a and not line.reconciled
            ),
        )
        invoice_ar = invoice.line_ids.filtered(
            lambda line: (
                line.account_id == customer_ar_b and not line.reconciled
            ),
        )
        if not payment_ar or not invoice_ar:
            return
        member_a = self._member_for(doc.group_id, company_a)
        member_b = self._member_for(doc.group_id, company_b)
        payable_account = (
            member_a.payable_account_id
            if member_a
            else self.env['account.account'].browse(2168)
        )
        receivable_account = (
            member_b.receivable_account_id
            if member_b
            else self.env['account.account'].browse(1020)
        )
        journal_a = self._general_journal(member_a, company_a)
        journal_b = self._general_journal(member_b, company_b)
        if not payable_account or not receivable_account:
            return
        if not customer_ar_a or not customer_ar_b:
            return
        if not journal_a or not journal_b:
            return

        ref = _('Agency receipt %s') % doc.name
        move_a = self._post_entry(
            company_a, journal_a, payment.date, ref,
            [
                {
                    'account_id': customer_ar_a.id,
                    'partner_id': payment.partner_id.id,
                    'debit': amount,
                    'credit': 0.0,
                    'name': doc.name,
                },
                {
                    'account_id': payable_account.id,
                    'partner_id': doc.counterpart_partner_id.id,
                    'debit': 0.0,
                    'credit': amount,
                    'name': doc.name,
                },
            ],
        )
        move_b = self._post_entry(
            company_b, journal_b, payment.date, ref,
            [
                {
                    'account_id': receivable_account.id,
                    'partner_id': doc.counterpart_partner_id.id,
                    'debit': amount,
                    'credit': 0.0,
                    'name': doc.name,
                },
                {
                    'account_id': customer_ar_b.id,
                    'partner_id': payment.partner_id.id,
                    'debit': 0.0,
                    'credit': amount,
                    'name': doc.name,
                },
            ],
        )

        payment_ar = payment.move_id.line_ids.filtered(
            lambda line: line.account_id == customer_ar_a,
        )
        reclass_ar = move_a.line_ids.filtered(
            lambda line: line.account_id == customer_ar_a,
        )
        if payment_ar and reclass_ar:
            (payment_ar + reclass_ar).reconcile()

        invoice_ar = invoice.line_ids.filtered(
            lambda line: line.account_id == customer_ar_b,
        )
        settlement_ar = move_b.line_ids.filtered(
            lambda line: line.account_id == customer_ar_b,
        )
        if invoice_ar and settlement_ar:
            (invoice_ar + settlement_ar).reconcile()

        doc.write({
            'origin_move_id': move_a.id,
            'counterpart_move_id': move_b.id,
            'agreement_state': 'confirmed',
            'origin_settlement_state': 'open',
            'counterpart_settlement_state': 'open',
        })
        return doc

    @api.model
    def _create_agency_receipt(self, payment, invoice, group):
        company_a = payment.company_id
        company_b = invoice.company_id
        amount = payment.amount
        member_a = self._member_for(group, company_a)
        member_b = self._member_for(group, company_b)
        if not member_a or not member_b:
            return

        payable_account = member_a.payable_account_id
        receivable_account = member_b.receivable_account_id
        customer_ar_a = payment.destination_account_id
        customer_ar_b = self._receivable_account(invoice)
        if not payable_account or not receivable_account:
            self.env['intercompany.exception'].create({
                'name': _('Missing IC accounts for payment %s') % payment.display_name,
                'type': 'mapping_missing',
                'severity': 'high',
                'state': 'open',
            })
            return
        if not customer_ar_a or not customer_ar_b:
            self.env['intercompany.exception'].create({
                'name': _('Missing customer AR account for payment %s') % payment.display_name,
                'type': 'mapping_missing',
                'severity': 'high',
                'state': 'open',
            })
            return

        journal_a = self._general_journal(member_a, company_a)
        journal_b = self._general_journal(member_b, company_b)
        if not journal_a or not journal_b:
            self.env['intercompany.exception'].create({
                'name': _('Missing general journal for payment %s') % payment.display_name,
                'type': 'mapping_missing',
                'severity': 'high',
                'state': 'open',
            })
            return

        ref = _('IC agency receipt %(payment)s') % {
            'payment': payment.display_name,
        }

        # A: clear the customer AR and recognise the intercompany liability.
        move_a = self._post_entry(
            company_a, journal_a, payment.date, ref,
            [
                {
                    'account_id': customer_ar_a.id,
                    'partner_id': payment.partner_id.id,
                    'debit': amount,
                    'credit': 0.0,
                    'name': payment.display_name,
                },
                {
                    'account_id': payable_account.id,
                    'partner_id': member_b.partner_id.id,
                    'debit': 0.0,
                    'credit': amount,
                    'name': _('Due to %(company)s') % {
                        'company': company_b.display_name,
                    },
                },
            ],
        )

        # B: recognise the intercompany receivable and clear the customer invoice.
        move_b = self._post_entry(
            company_b, journal_b, payment.date, ref,
            [
                {
                    'account_id': receivable_account.id,
                    'partner_id': member_a.partner_id.id,
                    'debit': amount,
                    'credit': 0.0,
                    'name': _('Due from %(company)s') % {
                        'company': company_a.display_name,
                    },
                },
                {
                    'account_id': customer_ar_b.id,
                    'partner_id': payment.partner_id.id,
                    'debit': 0.0,
                    'credit': amount,
                    'name': payment.display_name,
                },
            ],
        )

        # Local settlement: clear the customer AR in A and the customer invoice in B.
        payment_ar = payment.move_id.line_ids.filtered(
            lambda line: line.account_id == customer_ar_a,
        )
        reclass_ar = move_a.line_ids.filtered(
            lambda line: line.account_id == customer_ar_a,
        )
        if payment_ar and reclass_ar:
            (payment_ar + reclass_ar).reconcile()

        invoice_ar = invoice.line_ids.filtered(
            lambda line: line.account_id == customer_ar_b,
        )
        settlement_ar = move_b.line_ids.filtered(
            lambda line: line.account_id == customer_ar_b,
        )
        if invoice_ar and settlement_ar:
            (invoice_ar + settlement_ar).reconcile()

        transaction_type = self.env.ref(
            'sgc_intercompany.type_ic_invoice', raise_if_not_found=False,
        )
        return self.env['intercompany.document'].create({
            'group_id': group.id,
            'company_id': company_a.id,
            'counterpart_company_id': company_b.id,
            'origin_partner_id': payment.partner_id.id,
            'counterpart_partner_id': member_a.partner_id.id,
            'transaction_type_id': transaction_type.id if transaction_type else False,
            'date': payment.date,
            'amount_total': amount,
            'origin_move_id': move_a.id,
            'counterpart_move_id': move_b.id,
            'payment_id': payment.id,
            'invoice_id': invoice.id,
            'agency_receipt': True,
            'is_generated': True,
            'agreement_state': 'confirmed',
            'origin_settlement_state': 'open',
            'counterpart_settlement_state': 'open',
            'origin_reference': payment.display_name,
            'counterpart_reference': invoice.name,
        })