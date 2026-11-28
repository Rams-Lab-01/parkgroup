# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Reconciliation of the allocation register against the accounting ledger.

The register currently holds *source* figures: what a bank confirmation or the
escrow agent's allocation report said about each unit. Accounting entries for
historic invoices and receipts are deferred, so at this moment the ledger side
of every row is legitimately zero.

This module file wires up the reconciliation so that the moment those entries
exist, answering "does the accounting agree with the allocation?" is a click, not
a project:

* ``ledger_invoiced_amount``    -- posted customer invoices raised for the unit
* ``ledger_received_amount``    -- payments settled against those invoices
* ``ledger_received_in_escrow`` -- of those, the part that reached the project's
                                   escrow bank account
* ``reconciliation_state``      -- no source / pending / matched / variance
* ``reconciliation_variance``   -- allocated (source) less received into escrow

Nothing here creates, moves or posts anything. The sign-off fields
(``reconciled``, ``reconciled_on``, ``reconciled_by``, ``reconciliation_note``)
are a finance decision recorded against the register.

Computes are written batch-first: one search for invoices and one for payments
across the whole recordset, then aggregation in Python. Row-at-a-time searching
would issue ~450 queries to open a 226-row register.
"""

from odoo import api, fields, models, _
from odoo.exceptions import UserError

# Tolerance, in company currency, below which a difference is rounding rather
# than a genuine reconciliation break.
RECONCILIATION_TOLERANCE = 1.0


class EscrowAllocationReconciliation(models.Model):
    _inherit = 'escrow.allocation'

    # -- Ledger side (read-only; never written by this module) ---
    ledger_invoiced_amount = fields.Monetary(
        string='Invoiced (Accounting)',
        currency_field='currency_id',
        compute='_compute_ledger_totals',
        help='Posted customer invoices raised for this unit, from the general '
             'ledger. Zero while historic invoicing is still deferred.',
    )
    ledger_received_amount = fields.Monetary(
        string='Receipts (Accounting)',
        currency_field='currency_id',
        compute='_compute_ledger_totals',
        help='Payments settled against this unit\'s invoices, whatever bank they '
             'landed in.',
    )
    ledger_received_in_escrow = fields.Monetary(
        string='Received into Escrow (Accounting)',
        currency_field='currency_id',
        compute='_compute_ledger_totals',
        help='Of those receipts, the portion paid into this project\'s escrow bank '
             'account. This is the figure that should agree with "Allocated to '
             'Escrow (source)".',
    )
    ledger_open_amount = fields.Monetary(
        string='Still Outstanding (Accounting)',
        currency_field='currency_id',
        compute='_compute_ledger_totals',
        help='Invoiced less received. Expected until the payment plan runs its course.',
    )

    # -- Reconciliation verdict ---
    # Non-stored on purpose: these depend on the non-stored ledger amounts
    # above, and a stored computed field may not depend on a non-stored one.
    reconciliation_state = fields.Selection(
        [
            ('no_source', 'No Source Figure'),
            ('no_ledger', 'Awaiting Accounting Entries'),
            ('matched', 'Matched'),
            ('variance', 'Variance'),
        ],
        string='Reconciliation',
        compute='_compute_reconciliation',
        help='Whether the source allocation and the accounting ledger agree. '
             '"Awaiting Accounting Entries" is the expected state until the '
             'deferred invoice and receipt entries are created.',
    )
    reconciliation_variance = fields.Monetary(
        string='Reconciliation Variance',
        currency_field='currency_id',
        compute='_compute_reconciliation',
        help='Allocated to escrow (source) less received into escrow (accounting).',
    )

    # -- Finance sign-off ---
    reconciled = fields.Boolean(
        string='Signed Off',
        help='Set by finance once the source allocation and the accounting ledger '
             'agree for this unit, or once any residual difference is explained in '
             'the note.',
    )
    reconciled_on = fields.Datetime(
        string='Signed Off On',
        copy=False,
    )
    reconciled_by = fields.Many2one(
        'res.users',
        string='Signed Off By',
        copy=False,
    )
    # ``reconciliation_note`` is declared once, on the base model in
    # escrow_allocation.py -- it serves both the source flags and this sign-off.

    # -- Computes ---
    @api.depends_context('company')
    def _compute_ledger_totals(self):
        """Batch-read the ledger for every row in one pass.

        Receipts are counted from ``account.partial.reconcile`` -- the share of
        a receipt that was *actually applied* to each invoice -- rather than
        from the receipt's face amount. Counting ``account.payment.amount``
        once per invoice a payment happens to touch inflates a bulk receipt by
        the number of invoices it settles: one 1.1M payment spread over 35
        invoices was being reported as 38M.

        Reading partial reconciles also means a receipt booked straight off a
        bank statement line, with no ``account.payment`` record, is counted on
        exactly the same footing as a receipt that has one.

        All amounts are company-currency ledger balances, not invoice-currency
        totals, so a foreign-currency invoice reconciles against what actually
        landed.
        """
        allocations = self
        if not allocations:
            return

        contracts = allocations.mapped('contract_id')
        units = allocations.mapped('unit_id')
        if not contracts and not units:
            allocations._set_ledger_values(0.0, 0.0, 0.0)
            return

        invoices = self.env['account.move'].search([
            ('move_type', '=', 'out_invoice'),
            ('state', '=', 'posted'),
            '|',
            ('sold_id', 'in', contracts.ids),
            ('sold_property_id', 'in', units.ids),
        ])
        if not invoices:
            allocations._set_ledger_values(0.0, 0.0, 0.0)
            return

        invoice_ids = set(invoices.ids)

        # Escrow is resolved by BANK ACCOUNT, not by journal id: every journal
        # sitting on the project's escrow account counts, so a receipt booked
        # through a second journal on the same account is not lost.
        escrow_journals_by_project = {}
        for project in allocations.mapped('project_id'):
            account = project.escrow_account_id
            if not account:
                escrow_journals_by_project[project.id] = set()
                continue
            journals = self.env['account.journal'].search([
                ('type', 'in', ('bank', 'cash')),
                ('company_id', '=', project.company_id.id),
                ('default_account_id', '=', account.id),
            ])
            escrow_journals_by_project[project.id] = set(journals.ids)

        # Invoiced, in company currency, from the invoice's own receivable
        # lines. Those lines keep their full face value after payment, so this
        # does not drift as receipts land.
        invoiced_by_invoice = {}
        for invoice in invoices:
            receivable = invoice.line_ids.filtered(
                lambda line: line.account_id.account_type in (
                    'asset_receivable', 'liability_payable'))
            invoiced_by_invoice[invoice.id] = abs(sum(receivable.mapped('balance')))

        invoice_by_unit = {}
        invoice_by_contract = {}
        for invoice in invoices:
            if invoice.sold_property_id:
                invoice_by_unit.setdefault(invoice.sold_property_id.id, []).append(invoice.id)
            if invoice.sold_id:
                invoice_by_contract.setdefault(invoice.sold_id.id, []).append(invoice.id)

        # What each invoice actually received, and which journal it arrived in.
        applied_by_invoice = {}
        applied_by_invoice_journal = {}
        partials = self.env['account.partial.reconcile'].sudo().search([
            '|',
            ('credit_move_id.move_id', 'in', invoices.ids),
            ('debit_move_id.move_id', 'in', invoices.ids),
        ])
        for partial in partials:
            credit, debit = partial.credit_move_id, partial.debit_move_id
            credit_is_invoice = credit.move_id.id in invoice_ids
            debit_is_invoice = debit.move_id.id in invoice_ids
            if credit_is_invoice == debit_is_invoice:
                # Both sides are invoices (a write-off between them) or neither
                # is ours: neither is a customer receipt.
                continue
            invoice_line = credit if credit_is_invoice else debit
            counter_line = debit if credit_is_invoice else credit
            invoice_id = invoice_line.move_id.id
            applied_by_invoice[invoice_id] = (
                applied_by_invoice.get(invoice_id, 0.0) + partial.amount)
            key = (invoice_id, counter_line.move_id.journal_id.id)
            applied_by_invoice_journal[key] = (
                applied_by_invoice_journal.get(key, 0.0) + partial.amount)

        for allocation in allocations:
            invoice_ids_for_row = list(invoice_by_unit.get(allocation.unit_id.id, []))
            invoice_ids_for_row.extend(
                iid for iid in invoice_by_contract.get(allocation.contract_id.id, [])
                if iid not in invoice_ids_for_row)

            invoiced_total = sum(
                invoiced_by_invoice.get(iid, 0.0) for iid in invoice_ids_for_row)
            received_total = sum(
                applied_by_invoice.get(iid, 0.0) for iid in invoice_ids_for_row)

            escrow_journals = escrow_journals_by_project.get(
                allocation.project_id.id, set())
            escrow_total = 0.0
            if escrow_journals:
                for iid in invoice_ids_for_row:
                    for journal_id in escrow_journals:
                        escrow_total += applied_by_invoice_journal.get(
                            (iid, journal_id), 0.0)

            allocation._set_ledger_values(
                invoiced_total, received_total, escrow_total)

    def _set_ledger_values(self, invoiced, received, in_escrow):
        """Assign the three ledger amounts plus the derived outstanding figure."""
        self.ledger_invoiced_amount = invoiced
        self.ledger_received_amount = received
        self.ledger_received_in_escrow = in_escrow
        self.ledger_open_amount = invoiced - received

    @api.depends(
        'allocated_amount', 'has_source_data', 'ledger_received_in_escrow',
        'ledger_invoiced_amount',
    )
    def _compute_reconciliation(self):
        for allocation in self:
            if not allocation.has_source_data or not allocation.allocated_amount:
                # No figure from the source -- nothing to reconcile against.
                # A row the source left at zero is not "matched": matching it
                # would award a pass to the absence of a target.
                allocation.reconciliation_state = 'no_source'
                allocation.reconciliation_variance = 0.0
                continue

            ledger_has_entries = bool(
                allocation.ledger_invoiced_amount
                or allocation.ledger_received_in_escrow)

            if not ledger_has_entries:
                # The expected state while accounting entries are deferred.
                allocation.reconciliation_state = 'no_ledger'
                allocation.reconciliation_variance = 0.0
                continue

            variance = allocation.allocated_amount - allocation.ledger_received_in_escrow
            allocation.reconciliation_variance = variance
            allocation.reconciliation_state = (
                'matched' if abs(variance) <= RECONCILIATION_TOLERANCE
                else 'variance')

    # -- Actions ---
    def action_sign_off(self):
        """Record finance's acceptance of this unit's allocation.

        Records who signed off and when. Deliberately does *not* touch the
        ledger: signing off says "the source figure and the accounting agree, or
        the difference is explained", nothing more.
        """
        for allocation in self:
            if allocation.reconciliation_state == 'no_source':
                raise UserError(_(
                    'Cannot sign off %s: the source carried no escrow allocation '
                    'figure for this unit, so there is nothing to reconcile.'
                ) % allocation.display_name)
            if allocation.reconciliation_state == 'no_ledger':
                raise UserError(_(
                    'Cannot sign off %s yet: it has no accounting entries to '
                    'reconcile against. Create the invoice and receipt entries '
                    'first, then come back to this unit.'
                ) % allocation.display_name)
            if not (allocation.reconciliation_note or '').strip():
                raise UserError(_(
                    'Signing off %s requires a reconciliation note: cite the '
                    'document the allocation was read from and explain any '
                    'residual difference.'
                ) % allocation.display_name)
            allocation.write({
                'reconciled': True,
                'reconciled_on': fields.Datetime.now(),
                'reconciled_by': self.env.user.id,
            })
        return True

    def action_clear_sign_off(self):
        for allocation in self:
            allocation.write({
                'reconciled': False,
                'reconciled_on': False,
                'reconciled_by': False,
            })
        return True

    def action_view_invoices(self):
        """Open this unit's accounting invoices, to check the entries by hand."""
        self.ensure_one()
        domain = [('move_type', '=', 'out_invoice'), ('state', '=', 'posted')]
        if self.contract_id:
            domain += [('|', ('sold_id', '=', self.contract_id.id),
                        ('sold_property_id', '=', self.unit_id.id))]
        else:
            domain += [('sold_property_id', '=', self.unit_id.id)]
        return {
            'type': 'ir.actions.act_window',
            'name': _('Invoices - %s') % self.unit_id.display_name,
            'res_model': 'account.move',
            'view_mode': 'list,form',
            'domain': domain,
        }

    def action_view_project_statement(self):
        """The bank/auditor document covering this unit's project."""
        self.ensure_one()
        return self.env.ref(
            'sgc_escrow.action_report_escrow_project_statement'
        ).report_action(self.project_id)
