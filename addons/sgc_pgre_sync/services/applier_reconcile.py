"""PGRE Sync applier: copy PGRE's payment allocations (Phase B).

PGRE knows which invoice/bill a receipt settles; that allocation is read
read-only and mirrored. Nothing is ever guessed: a counterpart that does not
resolve to exactly one local posted document is parked for a human.
"""

import re

from .reconciler import liquidity_refusal

DOC_TYPES = ('asset_receivable', 'liability_payable')
OC_REF = re.compile(r'OC/\d{4}/\d+')
TOLERANCE = 0.01


class ReconcileMixin:
    """Mirror PGRE's account.partial.reconcile onto the local payment."""

    # -- source side (read-only) -------------------------------------------
    def hold_ids(self, model):
        param = self.env['ir.config_parameter'].sudo().get_param(
            'pgre_sync.hold.%s' % model) or ''
        return {int(i) for i in param.replace(' ', '').split(',') if i.isdigit()}

    @staticmethod
    def source_id(value):
        """The id of a many2one read from PGRE.

        search_read returns a many2one as [id, display_name]; the allocation
        read below crashed on PGRE because the pair was sent back as an id.
        """
        if isinstance(value, (list, tuple)):
            return value[0] if value else None
        return value if isinstance(value, int) else None

    def source_allocations(self, pgre_id):
        """[(pgre move id, amount or None)] for the payment's PGRE allocation."""
        # search_read yields a generator: it has no len/index and is consumed
        # by the first pass, so anything read twice is materialised here.
        rows = list(self.remote.search_read(
            'account.payment', [('id', '=', pgre_id)],
            ['move_id', 'reconciled_invoice_ids', 'reconciled_bill_ids']))
        if not rows:
            return []
        row = rows[0]
        move_id = self.source_id(row.get('move_id'))
        allocations = []
        if move_id:
            lines = self.remote.search_read(
                'account.move.line', [('move_id', '=', move_id)], ['id'])
            line_ids = [line['id'] for line in lines]
            if line_ids:
                partials = list(self.remote.search_read(
                    'account.partial.reconcile',
                    ['|', ('debit_move_id', 'in', line_ids),
                     ('credit_move_id', 'in', line_ids)],
                    ['debit_move_id', 'credit_move_id', 'amount']))
                others = []
                for partial in partials:
                    debit = self.source_id(partial['debit_move_id'])
                    credit = self.source_id(partial['credit_move_id'])
                    others.append(credit if debit in line_ids else debit)
                other_ids = list(dict.fromkeys(o for o in others if o is not None))
                if other_ids:
                    counterparts = self.remote.search_read(
                        'account.move.line', [('id', 'in', other_ids)], ['move_id'])
                    by_line = {line['id']: self.source_id(line['move_id'])
                               for line in counterparts}
                    for partial, other in zip(partials, others):
                        if by_line.get(other):
                            allocations.append((by_line[other], partial.get('amount')))
        if allocations:
            return allocations
        # Fallback: the payment's own reconciled document list (no amounts).
        ids = [self.source_id(doc) for doc in
               list(row.get('reconciled_invoice_ids') or []) +
               list(row.get('reconciled_bill_ids') or [])]
        return [(doc_id, None) for doc_id in dict.fromkeys(ids) if doc_id is not None]

    def source_document(self, pgre_move_id):
        rows = list(self.remote.search_read(
            'account.move', [('id', '=', pgre_move_id)],
            ['move_type', 'ref', 'partner_id', 'company_id', 'currency_id',
             'state', 'amount_total', 'invoice_date']))
        return rows[0] if rows else {}

    # -- local side --------------------------------------------------------
    @staticmethod
    def narrow_by_invoice_date(candidates, source):
        """Candidates carrying PGRE's invoice date; empty when PGRE has none.

        Equal installments of one contract share the amount; PGRE's invoice
        date tells them apart. Measured on the clone: date leaves exactly one
        candidate for 153 of 186 invoices and never leaves two. "Only one of
        them is still open" was rejected: it picked a different invoice than
        PGRE allocated in 13 cases.
        """
        source_date = str(source.get('invoice_date') or '')
        return candidates.filtered(
            lambda m: source_date and str(m.invoice_date) == source_date)

    def resolve_counterpart(self, source):
        """(local posted document, reason when it cannot be resolved)."""
        pgre_id = source.get('id')
        if pgre_id in self.hold_ids('account.move'):
            return None, 'on the hold list (pgre_sync.hold.account.move)'
        Move = self.env['account.move'].sudo()
        binding = self.binding_model.get_binding('account.move', pgre_id)
        mirror = Move.browse(binding.vps_id) if binding else Move.browse()
        mirror_ok = mirror.exists() and mirror.state == 'posted'
        if source.get('move_type') == 'in_invoice':
            return (mirror, '') if mirror_ok else (None, 'no mirrored posted vendor bill')
        if self.bound_only:
            # Owner's rule (8 Dec): copy only the highest-confidence matches. A
            # PGRE document is trusted only when the local document is its bound
            # mirror; a contract + amount (+ date) inference is held for a person.
            return (mirror, '') if mirror_ok else \
                (None, 'no bound posted mirror of the PGRE document (held for review)')
        if source.get('move_type') == 'out_invoice':
            match = OC_REF.search(source.get('ref') or '')
            contract_model = self.env.get('sale.contract')
            # env.get() returns an EMPTY recordset for a model that exists, so
            # `not contract_model` would park every customer invoice; only a
            # missing model returns None.
            if not match or contract_model is None or \
                    'pgre_contract_no' not in contract_model._fields:
                return None, 'no OC contract reference on the PGRE invoice'
            contract = contract_model.sudo().search(
                [('pgre_contract_no', '=', match.group(0))], limit=2)
            if len(contract) != 1:
                return None, 'contract %s not found once' % match.group(0)
            domain = [('move_type', '=', 'out_invoice'), ('state', '=', 'posted')]
            if 'sgc_sale_contract_id' in Move._fields:
                domain.append(('sgc_sale_contract_id', '=', contract.id))
            else:
                return None, 'account.move has no sgc_sale_contract_id'
            total = source.get('amount_total') or 0.0
            candidates = Move.search(domain).filtered(
                lambda m: abs(m.amount_total - total) <= TOLERANCE)
            if len(candidates) > 1:
                source_date = str(source.get('invoice_date') or '')
                dated = self.narrow_by_invoice_date(candidates, source)
                if len(dated) == 1:
                    return dated, ''
                if len(dated) > 1:
                    return None, ('%s local invoices match contract %s, amount %s and '
                                  'PGRE invoice date %s'
                                  % (len(dated), match.group(0), total, source_date))
            if len(candidates) != 1:
                return None, ('%s local invoices match contract %s and amount %s'
                              % (len(candidates), match.group(0), total))
            return candidates, ''
        return None, 'PGRE document type %s is not mirrored' % source.get('move_type')

    def open_counterpart_lines(self, payment):
        """The payment's receivable/payable line that is still open.

        Selected by account type, not by exclusion: Odoo 19 posts the cash side
        of a payment on the outstanding receipts/payments account, not on the
        journal's own account, so "everything but the journal account" counts
        the liquidity line as a counterpart. A payment with no
        receivable/payable line (a transfer, a cash-side payment) has nothing
        to allocate and is parked.
        """
        return payment.move_id.line_ids.filtered(
            lambda l: not l.reconciled and l.account_id.account_type in DOC_TYPES)

    def allocation_lines(self, payment, document):
        """(payment counterpart line, document line, reason when refused)."""
        # reconcile() raises on a draft entry, and one raise aborts the whole
        # sweep, so an unposted payment is parked here - in the dry run too, so
        # the report shows it instead of promising an allocation that fails.
        if payment.move_id.state != 'posted':
            return None, None, 'the local payment is not posted'
        pay_lines = self.open_counterpart_lines(payment)
        doc_lines = document.line_ids.filtered(
            lambda l: not l.reconciled and l.account_id.account_type in DOC_TYPES)
        if len(pay_lines) != 1:
            return None, None, 'payment has %s open receivable/payable lines' % len(pay_lines)
        if not doc_lines:
            # Settled here already - by another payment, or by the migration.
            # Re-reconciling it would be the double entry the guardrails exist
            # to prevent, so it is parked under its own reason.
            return None, None, 'the local document is already fully reconciled'
        if len(doc_lines) != 1:
            return None, None, 'document has %s open receivable/payable lines' % len(doc_lines)
        pay_line, doc_line = pay_lines, doc_lines
        # A6: the custodian rule - never reconcile cash/bank against bank/cash
        # book. Only receivable/payable lines reach this point, so a cash or
        # bank line can never be reconciled; the check stays as the last word.
        refusal = liquidity_refusal(pay_line | doc_line)
        if refusal:
            return None, None, refusal
        # Odoo only reconciles lines sitting on the same account; a counterpart
        # left on the outstanding receipts/payments account is parked rather
        # than handed to reconcile() and raised.
        if pay_line.account_id != doc_line.account_id:
            return None, None, ('payment counterpart is on %s, the document line on %s'
                                % (pay_line.account_id.display_name,
                                   doc_line.account_id.display_name))
        if pay_line.company_id != doc_line.company_id:
            return None, None, 'company differs'
        if pay_line.currency_id != doc_line.currency_id:
            return None, None, 'currency differs'
        if (pay_line.partner_id or doc_line.partner_id) and \
                pay_line.partner_id != doc_line.partner_id:
            return None, None, 'partner differs'
        return pay_line, doc_line, ''

    # -- entry points ------------------------------------------------------
    def match_allocations(self, pgre_id):
        """Copy PGRE's allocation for one payment. Returns the number applied."""
        binding = self.binding_model.get_binding('account.payment', pgre_id)
        payment = self.env['account.payment'].sudo().browse(binding.vps_id) if binding \
            else self.env['account.payment'].sudo()
        if not payment.exists():
            return 0
        counterparts = payment.move_id.line_ids.filtered(
            lambda l: l.account_id.account_type in DOC_TYPES)
        if not counterparts:
            # Not a receipt/payment against a document: a transfer or a
            # cash-side payment. Parked so the dry run shows why it was skipped
            # instead of dropping it without a trace.
            self._log('conflict', 'Parked account.payment pgre #%s: the payment has no '
                      'receivable/payable line (a transfer or a cash-side payment).'
                      % pgre_id, model='account.payment', pgre_id=pgre_id,
                      vps_id=payment.id)
            return 0
        if all(counterparts.mapped('reconciled')):
            return 0  # already fully allocated here: nothing to copy, no PGRE call
        applied = 0
        for source_move_id, source_amount in self.source_allocations(pgre_id):
            source = self.source_document(source_move_id)
            # ids only, so a worklist can be built without parsing the summary
            refs = {'pgre_document': source_move_id}
            if not source:
                self._log('conflict', 'Parked account.payment pgre #%s: PGRE document '
                          '#%s could not be read.' % (pgre_id, source_move_id),
                          model='account.payment', pgre_id=pgre_id, vps_id=payment.id,
                          payload=refs)
                continue
            document, reason = self.resolve_counterpart(source)
            refs['local_document'] = document.id if document else 0
            if not document:
                self._log('conflict', 'Parked account.payment pgre #%s: PGRE document '
                          '#%s has no local counterpart - %s.'
                          % (pgre_id, source_move_id, reason),
                          model='account.payment', pgre_id=pgre_id, vps_id=payment.id,
                          payload=refs)
                continue
            pay_line, doc_line, reason = self.allocation_lines(payment, document)
            if not pay_line:
                self._log('conflict', 'Parked account.payment pgre #%s against %s: %s.'
                          % (pgre_id, document.name or document.id, reason),
                          model='account.payment', pgre_id=pgre_id, vps_id=payment.id,
                          payload=refs)
                continue
            residual = min(abs(pay_line.amount_residual), abs(doc_line.amount_residual))
            # Owner's rule: same amounts as PGRE. reconcile() always settles the
            # whole of the smaller residual, so anything but an exact match
            # (a partial allocation, a diverging residual) is parked, never
            # approximated. ponytail: exact partial amounts need a supported
            # partial-reconcile API; until then a human decides these.
            if source_amount is not None and abs(source_amount - residual) > TOLERANCE:
                self._log('conflict', 'Parked account.payment pgre #%s against %s: PGRE '
                          'allocated %s but %s is open here.'
                          % (pgre_id, document.name or document.id, source_amount, residual),
                          model='account.payment', pgre_id=pgre_id, vps_id=payment.id,
                          payload=refs)
                continue
            if self.dry_run:
                self._log('write', 'Would reconcile account.payment %s (pgre #%s) with %s '
                          'for %s.' % (payment.name or payment.id, pgre_id,
                                       document.name or document.id, residual),
                          model='account.payment', pgre_id=pgre_id, vps_id=payment.id,
                          payload=refs)
                applied += 1
                continue
            (pay_line | doc_line).reconcile()
            applied += 1
            self._log('write', 'Reconciled account.payment %s (pgre #%s) with %s for %s, '
                      'as allocated on PGRE.' % (payment.name or payment.id, pgre_id,
                                                 document.name or document.id, residual),
                      model='account.payment', pgre_id=pgre_id, vps_id=payment.id,
                      payload=refs)
        return applied

    def match_all_allocations(self, pgre_ids=None):
        """Repair entry point: copy allocations for bound payments."""
        domain = [('model', '=', 'account.payment')]
        if pgre_ids:
            domain.append(('pgre_id', 'in', list(pgre_ids)))
        totals = {'applied': 0, 'payments': 0, 'errors': 0}
        for binding in self.binding_model.search(domain):
            totals['payments'] += 1
            # One bad payment must not abort the sweep: a raise here rolls back
            # every allocation made before it, so it is contained in a savepoint
            # and recorded as an error instead.
            try:
                with self.env.cr.savepoint():
                    totals['applied'] += self.match_allocations(binding.pgre_id)
            except Exception as exc:
                totals['errors'] += 1
                self._log('error', 'Allocation match failed for account.payment pgre #%s: %s'
                          % (binding.pgre_id, exc), model='account.payment',
                          pgre_id=binding.pgre_id, vps_id=binding.vps_id)
        return totals
