"""PGRE Sync applier: account.move paths."""

import json
import logging

from odoo import fields

from . import specs
from .applier_base import (
    DependencyMissing,
    _split_code,
    norm_key,
    source_write_date,
    source_write_date_str,
)

_logger = logging.getLogger(__name__)

#: Sentinel returned by ``_sync_lines`` for a posted move whose source lines
#: diverged (must not be written, but must be flagged).
POSTED_LINE_DRIFT = 'POSTED_LINE_DRIFT'

#: Odoo freezes these on a posted move; writing them raises
#: "You cannot modify the following readonly fields on the posted move".
POSTED_READONLY_FIELDS = ('date', 'invoice_date', 'invoice_date_due')


class MoveMixin:
    """Create/update/line-diff/state handling for account.move.

    Expects ``self`` to be a ``PgreApplierBase`` (env, remote, dry_run,
    binding/log models, resolve_* helpers) - composed in ``applier``.
    """

    # -- entry point -------------------------------------------------------
    def apply_move(self, record, binding):
        tag = self.company_tag(record.get('company_id'))
        vals = self.move_header_vals(record, tag)
        source_state = record.get('state') or 'draft'

        if not binding:
            if record.get('origin_payment_id'):
                return self.skip_covered_move(
                    record, 'is the journal entry of a legacy payment; the '
                    'account.payment path books it')
            twin = self.find_migrated_twin(
                record.get('name'), vals['company_id'], (vals['move_type'],),
                partner_id=vals.get('partner_id'), date=record.get('date'))
            if twin:
                return self.skip_covered_move(
                    record, 'already loaded by the migration as account.move %s '
                    '(%s)' % (twin.id, twin.name))
            if vals['move_type'] != 'entry':
                twin = self.find_installment_twin(
                    record.get('ref'), vals['company_id'], (vals['move_type'],),
                    vals.get('partner_id'), record.get('amount_total'))
                if twin:
                    return self.skip_covered_move(
                        record, 'already booked locally as account.move %s (%s), same '
                        'partner, amount and reference' % (twin.id, twin.name))
            self.create_move(record, vals, tag, source_state)
            return 'created'
        return self.update_move(record, binding, vals, source_state)

    def skip_covered_move(self, record, why):
        """Log and skip a source move that is already booked locally.

        Deliberately creates no binding: vps_id must stay a mirror this engine
        built, otherwise the migrated move would be rewritten by later polls.
        """
        self._log('skip', 'account.move (pgre #%s, %s) %s; not creating a duplicate.'
                  % (record.get('id'), record.get('name'), why),
                  model='account.move', pgre_id=record.get('id'))
        return 'skipped'

    def move_header_vals(self, record, tag):
        partner = self.resolve_partner(record.get('partner_id'))
        company = self.resolve_company(record.get('company_id'))
        move_type = record.get('move_type') or 'entry'
        # sale/purchase moves must land in a journal of the matching nature
        jtype = {'out_invoice': 'sale', 'out_refund': 'sale',
                 'in_invoice': 'purchase', 'in_refund': 'purchase'}.get(move_type)
        journal = self.resolve_journal(record.get('journal_id'),
                                       company=company, jtype=jtype)
        # Legacy pgre data contains moves whose company disagrees with their
        # journal's company. Reallocating those between legal entities would
        # silently move money, so park them for a human decision instead.
        if journal.company_id != company:
            raise DependencyMissing(
                'Journal %s belongs to %s but the record company is %s'
                % (journal.code, journal.company_id.display_name,
                   company.display_name),
                model='account.move', pgre_id=record.get('id'))
        vals = {
            'move_type': move_type,
            'date': record.get('date'),
            'journal_id': journal.id,
            'company_id': company.id,
        }
        if partner:
            vals['partner_id'] = partner.id
        for src, dst in specs.MOVE_HEADER_MIRROR.items():
            value = record.get(src)
            if value in (None, ''):
                continue
            if src in ('partner_id', 'journal_id', 'company_id', 'move_type', 'date'):
                continue  # already handled
            if src == 'invoice_date':
                vals['invoice_date'] = value
            elif src == 'invoice_date_due':
                vals['invoice_date_due'] = value
            elif src == 'ref':
                vals['ref'] = self.prefixed(tag, value)
            elif src == 'currency_id':
                vals['currency_id'] = self.resolve_currency(value).id
        vals.update(self.unit_vals(record))
        return vals

    def create_move(self, record, header_vals, tag, source_state):
        pgre_id = record.get('id')
        move_vals = dict(header_vals)
        if self.dry_run:
            line_ids = list(record.get('invoice_line_ids') or []) + \
                list(record.get('line_ids') or [])
            self._log('create', 'Would create account.move (pgre #%s, %s, state=%s, '
                      '%s line(s)).' % (pgre_id, move_vals.get('move_type'), source_state,
                                        len(line_ids)),
                      model='account.move', pgre_id=pgre_id, payload=record)
            return 'created'
        # unit/project are stored computed fields on account.move: create drops
        # a value passed for them, a write after create keeps it.
        unit_vals = {k: move_vals.pop(k) for k in ('property_id', 'project_id') if k in move_vals}
        move = self.env['account.move'].create(move_vals)
        if unit_vals:
            move.write(unit_vals)
        self.sync_lines(record, move)
        binding = self.binding_model.bind('account.move', pgre_id, move.id,
                                          source_write_date_str(record))
        self.finalize_state(record, binding, move, pgre_id, source_state, created=True)
        return 'created'

    def writable_fields(self, move, changed):
        """Drop header fields Odoo has frozen on a posted move.

        Writing date/invoice_date/invoice_date_due on a posted move raises
        UserError, which surfaced as four imports stranded in needs_review
        even though the move itself had mirrored correctly.
        """
        if move.state == 'posted':
            return [f for f in changed if f not in POSTED_READONLY_FIELDS]
        return changed

    def update_move(self, record, binding, header_vals, source_state):
        pgre_id = record.get('id')
        move = self.env['account.move'].browse(binding.vps_id)
        if not move.exists():
            # Dangling binding (VPS record deleted by hand): treat the source as
            # new, so the payment-entry and migrated-twin guards run before any
            # rebuild - mirrors were deleted precisely because the migration
            # already holds the entry.
            self._log('info', 'Binding pgre #%s points at a missing VPS record; '
                      'treating the source as new.' % pgre_id,
                      model='account.move', pgre_id=pgre_id)
            if not self.dry_run:
                binding.unlink()
            return self.apply_move(record, None)
        self.conflict_guard(binding, move)
        if source_state == 'draft' and move.state == 'posted':
            # A2: the source went back to draft. Nothing at all may be written to
            # the posted mirror (ref/partner included) - flag it and stop.
            if not self.dry_run and binding.state != 'conflict':
                binding.state = 'needs_review'
            self._log('conflict', 'Source move pgre #%s went back to draft while the '
                      'VPS copy %s is posted - nothing written, needs review.'
                      % (pgre_id, move.name or move.id),
                      model='account.move', pgre_id=pgre_id, vps_id=move.id)
            return 'parked'
        self.fill_blank_unit(move, header_vals)

        if self.dry_run:
            changed = self.writable_fields(move, self.changed_fields(move, header_vals))
            line_note = self.line_diff_note(record, move)
            if changed or line_note:
                self._log('write', 'Would update account.move %s (pgre #%s): %s%s'
                          % (move.name or move.id, pgre_id,
                             ', '.join(changed) or 'no header change', line_note),
                          model='account.move', pgre_id=pgre_id, vps_id=move.id)
                outcome = 'updated'
            else:
                self._log('skip', 'account.move %s (pgre #%s) already in sync.'
                          % (move.name or move.id, pgre_id),
                          model='account.move', pgre_id=pgre_id, vps_id=move.id)
                outcome = 'skipped'
            self.state_transition_log_only(record, binding, move, source_state)
            return outcome

        changed = self.writable_fields(move, self.changed_fields(move, header_vals))
        if changed:
            move.write({k: header_vals[k] for k in changed})
        line_note = self.sync_lines(record, move)
        drift = line_note == POSTED_LINE_DRIFT
        if drift:
            self._log('conflict', 'Source line drift on POSTED move %s (pgre #%s) - '
                      'lines untouched, needs review.' % (move.name, pgre_id),
                      model='account.move', pgre_id=pgre_id, vps_id=move.id)
            line_note = ' (posted move line drift flagged)'
        mutated = self.finalize_state(record, binding, move, pgre_id, source_state,
                                      created=False, changed=changed, line_note=line_note)
        if not move.exists():
            return 'deleted'  # cancelled at source, draft mirror removed
        if drift and move.state == 'posted':
            # after finalize_state, which would otherwise write 'synced' over it;
            # a copy cancelled with its source has nothing left to review
            binding.state = 'needs_review'
        return 'updated' if (changed or line_note or mutated) else 'skipped'

    # -- line synchronization ----------------------------------------------
    def source_line_ids(self, record):
        # invoice_line_ids and line_ids overlap for non-invoice entries, so a
        # plain concat yields each id twice. create_source_lines would then make
        # duplicate lines while bind() (idempotent) records only one binding,
        # leaving untracked zero-value lines that break _check_balanced later.
        ids = list(record.get('invoice_line_ids') or []) + list(record.get('line_ids') or [])
        return list(dict.fromkeys(ids))

    def read_source_lines(self, line_ids):
        if not line_ids:
            return []
        rows = self.remote.read('account.move.line', line_ids, specs.MOVE_LINE_FIELDS)
        return [row for row in rows if row.get('id') in set(line_ids)]

    def posted_line_drift(self, move, source_ids):
        """True when the source line set/payload diverges from a posted move's
        mirror lines (which must not be touched)."""
        line_bindings = self.binding_model.search([
            ('model', '=', 'account.move.line'),
            ('vps_id', 'in', move.line_ids.ids)])
        bound = {b.pgre_id for b in line_bindings}
        rows = self.read_source_lines(list(source_ids))
        # invoice tax lines are Odoo's own (see line_vals); older mirrors bound them
        own = {r['id'] for r in rows if r.get('display_type') == 'tax'} \
            if move.move_type != 'entry' else set()
        if bound - own != set(source_ids) - own:
            return True
        by_id = {row['id']: row for row in rows}
        for line in move.line_ids:
            # [:1] guards against a duplicate binding for the same vps line -
            # field access on a multi-record set would raise 'singleton'.
            binding = line_bindings.filtered(lambda b, l=line: b.vps_id == l.id)[:1]
            if not binding:
                continue
            row = by_id.get(binding.pgre_id)
            if not row:
                continue
            if (float(line.quantity or 0), float(line.price_unit or 0)) != (
                    float(row.get('quantity') or 0), float(row.get('price_unit') or 0)):
                return True
        return False

    def sync_lines(self, record, move):
        """Create/update/delete mirror lines; returns a note for the log.

        The sentinel ``POSTED_LINE_DRIFT`` flags an untouched-but-diverged
        posted move so the caller can raise a needs_review conflict.
        """
        if move.state != 'draft':
            source_ids = self.source_line_ids(record)
            if self.posted_line_drift(move, source_ids):
                return POSTED_LINE_DRIFT
            return ' (posted move: %d source line(s) left untouched)' % len(source_ids)
        line_bindings = self.binding_model.search([
            ('model', '=', 'account.move.line'),
            ('vps_id', 'in', move.line_ids.ids)])
        source_rows = self.read_source_lines(self.source_line_ids(record))
        by_source = {row['id']: row for row in source_rows}
        by_vps = {b.vps_id: b for b in line_bindings}

        if not line_bindings:
            if not source_rows:
                return ''
            # legacy imported rows: no per-line bindings -> wholesale rebuild
            move.line_ids.unlink()
            self.create_source_lines(move, source_rows)
            return ' (legacy draft move: %d line(s) rebuilt from source)' % len(source_rows)
        return self.diff_lines(move, by_source, by_vps)

    def diff_lines(self, move, by_source, by_vps):
        # Odoo checks the balance after every single line write; adding the two
        # sides of a new pair one by one fails on the first. Check once, at the end.
        with move._check_balanced({'records': move}):
            return self._diff_lines(move, by_source, by_vps)

    def _diff_lines(self, move, by_source, by_vps):
        created = updated = deleted = 0
        # removed at source
        for vps_id, binding in list(by_vps.items()):
            if binding.pgre_id not in by_source:
                line = self.env['account.move.line'].browse(vps_id)
                if line.exists() and move.state == 'draft':
                    line.unlink()
                    binding.unlink()
                    deleted += 1
        for pgre_lid, row in by_source.items():
            existing = self.binding_model.get_binding('account.move.line', pgre_lid)
            vals = self.line_vals(row, move)
            if not vals:
                continue
            if existing and existing.vps_id:
                line = self.env['account.move.line'].browse(existing.vps_id)
                if line.exists():
                    changed = self.changed_fields(line, vals)
                    if changed:
                        line.write({k: vals[k] for k in changed})
                        updated += 1
                    existing.write({'source_write_date': source_write_date_str(row) or
                                    existing.source_write_date})
                    continue
            new_line = self.env['account.move.line'].create(
                dict(vals, move_id=move.id))
            self.binding_model.bind('account.move.line', pgre_lid, new_line.id,
                                    source_write_date_str(row))
            created += 1
        if created or updated or deleted:
            return ' (lines: +%d ~%d -%d)' % (created, updated, deleted)
        return ''

    def create_source_lines(self, move, source_rows):
        prepared = []
        for row in source_rows:
            vals = self.line_vals(row, move)
            if not vals:
                continue
            prepared.append((row['id'], row, dict(vals, move_id=move.id)))
        if not prepared:
            return
        # Create in ONE call: Odoo re-runs _check_balanced after every line
        # create, so building a balanced entry one line at a time raises as
        # soon as the first side lands (debit 0 vs credit 10,000). A single
        # create validates only once, with every line present.
        new_lines = self.env['account.move.line'].create([v for _, _, v in prepared])
        for (pgre_id, row, _), line in zip(prepared, new_lines):
            self.binding_model.bind('account.move.line', pgre_id, line.id,
                                    source_write_date_str(row))

    def line_vals(self, row, move):
        if move.move_type != 'entry' and row.get('display_type') == 'tax':
            # Odoo builds an invoice's tax lines itself from the product lines'
            # taxes; a copied source tax line would sit beside it at zero.
            return None
        account = self.resolve_account(row.get('account_id'), company=move.company_id)
        if not account:
            return None
        vals = {}
        for src, dst in specs.MOVE_LINE_MIRROR.items():
            value = row.get(src)
            if src == 'name':
                vals[dst] = value or '/'
                continue
            if src == 'date':
                if value and value != move.date:
                    vals[dst] = value
                continue
            if src == 'account_id':
                continue                       # resolved company-aware below
            if src == 'tax_ids':
                continue
            if src == 'product_id':
                continue
            if value in (None, '', False, []):
                continue
            vals[dst] = value
        vals['account_id'] = account.id
        # A journal entry carries its value solely in debit/credit. An invoice
        # instead derives it from quantity x price_unit, so writing debit/credit
        # there would fight Odoo's own computation - apply them to entries only,
        # or every mirrored entry lands structurally valid but worth zero.
        if move.move_type == 'entry':
            for side in ('debit', 'credit'):
                if row.get(side):
                    vals[side] = row[side]
        # A receivable/payable line on an invoice must carry display_type
        # 'payment_term' AND a due date - _check_payable_receivable XORs the
        # two. Odoo only infers 'payment_term' via _compute_display_type when
        # display_type is empty, and MOVE_LINE_MIRROR copies the source value
        # through, so the inference never runs and the create is rejected.
        # Mirror Odoo's own convention instead of fighting the constraint.
        # Restricted to invoices/bills: that constraint only guards documents,
        # and stamping an entry line 'payment_term' hides it and blocks its
        # deletion (_prevent_automatic_line_deletion).
        if move.move_type in ('out_invoice', 'out_refund',
                              'in_invoice', 'in_refund') \
                and account.account_type in ('asset_receivable', 'liability_payable'):
            vals['display_type'] = 'payment_term'
            if not vals.get('date_maturity'):
                vals['date_maturity'] = move.invoice_date_due or move.date
            # Odoo does not derive this line's amount when lines are added one
            # by one, so without the source's the invoice never balances.
            for side in ('debit', 'credit'):
                if row.get(side):
                    vals[side] = row[side]
        taxes = self.resolve_taxes(row.get('tax_ids'), company=move.company_id)
        if taxes:
            vals['tax_ids'] = [(6, 0, taxes.ids)]
        product = self.resolve_product(row.get('product_id'), company=move.company_id)
        if product:
            vals['product_id'] = product.id
        return vals

    # -- state handling ------------------------------------------------------
    def finalize_state(self, record, binding, move, pgre_id, source_state,
                       created=False, changed=None, line_note=''):
        """Applies state transitions; preserves an existing 'conflict' flag
        (set by the drift/conflict guards) instead of downgrading to synced.
        Returns True when a transition mutated the record."""
        mutated = False
        if source_state == 'posted' and move.state == 'draft':
            move.action_post()
            self.adopt_source_number(move, record.get('name'), 'account.move', pgre_id)
            mutated = True
            self._log('post', 'Posted account.move %s (pgre #%s).' % (move.name, pgre_id),
                      model='account.move', pgre_id=pgre_id, vps_id=move.id)
        elif source_state == 'cancel':
            self.handle_cancel(record, binding, move, pgre_id)
            return True
        elif source_state == 'draft' and move.state == 'posted' and not created:
            binding.state = 'needs_review'
            self._log('conflict', 'Source move pgre #%s went back to draft while the '
                      'VPS copy is posted - left untouched, needs review.' % pgre_id,
                      model='account.move', pgre_id=pgre_id, vps_id=move.id)
            return True
        action = 'create' if created else ('write' if changed else 'skip')
        summary = 'account.move %s (pgre #%s)%s%s' % (
            move.name or move.id, pgre_id,
            ' header: %s' % ', '.join(changed) if changed else '',
            line_note)
        self._log(action, summary, model='account.move', pgre_id=pgre_id, vps_id=move.id)
        vals = {
            'source_write_date': source_write_date_str(record),
            'last_applied': fields.Datetime.now(),
            'last_error': False,
            'mirror_snapshot': json.dumps(self.mirror_snapshot(move)),
        }
        if binding.state not in ('conflict', 'needs_review'):
            vals['state'] = 'synced'
        binding.write(vals)
        return mutated

    def cancelled_binding_vals(self, record, binding, move):
        """Binding values for a mirror cancelled with its source.

        needs_review stays sticky (A3): only action_resolve_review clears it.
        """
        vals = {'last_error': False,
                'source_write_date': source_write_date_str(record),
                'last_applied': fields.Datetime.now(),
                'mirror_snapshot': json.dumps(self.mirror_snapshot(move))}
        if binding.state not in ('conflict', 'needs_review'):
            vals['state'] = 'synced'
        return vals

    def handle_cancel(self, record, binding, move, pgre_id):
        if move.state == 'draft':
            if not self.dry_run:
                # line bindings first - move.unlink() cascades the rows away
                self.delete_line_bindings(move)
                binding.unlink()
                move.unlink()
            self._log('delete', 'Source move pgre #%s is cancelled; draft mirror removed.'
                      % pgre_id, model='account.move', pgre_id=pgre_id, vps_id=move.id)
        elif move.state == 'cancel':
            binding.write(self.cancelled_binding_vals(record, binding, move))
            self._log('skip', 'Source move pgre #%s is cancelled and so is the VPS copy %s.'
                      % (pgre_id, move.name),
                      model='account.move', pgre_id=pgre_id, vps_id=move.id)
        elif not self.is_applied(move):
            # Nothing is matched to it, so following the source loses nothing.
            if not self.dry_run:
                move.button_draft()
                move.button_cancel()
                binding.write(self.cancelled_binding_vals(record, binding, move))
            self._log('write', 'Source move pgre #%s is cancelled; the VPS copy %s had '
                      'nothing applied to it and was cancelled too.' % (pgre_id, move.name),
                      model='account.move', pgre_id=pgre_id, vps_id=move.id)
        else:
            binding.state = 'needs_review'
            self._log('conflict', 'Source move pgre #%s is cancelled but the VPS copy '
                      '(%s) is posted and has payments applied - left untouched, needs '
                      'review.' % (pgre_id, move.name),
                      model='account.move', pgre_id=pgre_id, vps_id=move.id)

    def state_transition_log_only(self, record, binding, move, source_state):
        """Dry-run twin of finalize_state's state logic."""
        pgre_id = record.get('id')
        if source_state == 'posted' and move.state == 'draft':
            self._log('post', 'Would post account.move %s (pgre #%s).'
                      % (move.name or move.id, pgre_id),
                      model='account.move', pgre_id=pgre_id, vps_id=move.id)
        elif source_state == 'cancel':
            if move.state == 'draft':
                self._log('delete', 'Would delete draft mirror of cancelled source move '
                          'pgre #%s.' % pgre_id,
                          model='account.move', pgre_id=pgre_id, vps_id=move.id)
            elif move.state == 'cancel':
                pass
            elif not self.is_applied(move):
                self._log('write', 'Source cancelled (pgre #%s): would cancel the VPS copy '
                          '%s, nothing is applied to it.' % (pgre_id, move.name),
                          model='account.move', pgre_id=pgre_id, vps_id=move.id)
            else:
                self._log('conflict', 'Source cancelled, VPS posted with payments applied '
                          '(pgre #%s) - would flag needs_review.' % pgre_id,
                          model='account.move', pgre_id=pgre_id, vps_id=move.id)
        elif source_state == 'draft' and move.state == 'posted':
            self._log('conflict', 'Source back to draft while VPS posted (pgre #%s) - '
                      'would flag needs_review.' % pgre_id,
                      model='account.move', pgre_id=pgre_id, vps_id=move.id)

    # -- posted corrections (owner, 4 Dec 2026) -------------------------------
    def local_copy(self, record):
        """The local move holding this PGRE move: its binding, else the migrated
        twin (legacy number), else Odoo's own invoice for the same installment."""
        binding = self.binding_model.get_binding('account.move', record.get('id'))
        if binding and binding.vps_id:
            move = self.env['account.move'].browse(binding.vps_id).exists()
            return move, binding
        company = self.resolve_company(record.get('company_id'))
        move_type = record.get('move_type') or 'entry'
        partner = self.find_partner(record.get('partner_id'))
        move = self.find_migrated_twin(record.get('name'), company.id, (move_type,),
                                       partner_id=partner.id if partner else None,
                                       amount=record.get('amount_total'))
        if not move and move_type != 'entry':
            move = self.find_installment_twin(record.get('ref'), company.id, (move_type,),
                                              partner.id if partner else None,
                                              record.get('amount_total'))
        return move, None

    def find_partner(self, value):
        """resolve_partner that never creates a contact (corrections only look up)."""
        saved, self.dry_run = self.dry_run, True
        try:
            return self.resolve_partner(value)
        finally:
            self.dry_run = saved

    def correct_posted(self, record, since=None):
        """Copy PGRE's account corrections onto the local copy of a posted move.

        Only a line's account is changed, and only on lines that are matched to
        nothing (no receipt, payment or bank line), so no reconciliation moves.
        Amount or partner differences are flagged for review, never applied:
        changing them would undo allocations or Odoo's own invoicing.
        """
        pgre_id = record.get('id')
        move, binding = self.local_copy(record)
        if not move or move.state != 'posted':
            return 'skipped'
        rows = [r for r in self.read_source_lines(record.get('line_ids') or [])
                if r.get('display_type') not in ('line_section', 'line_note')]
        # only lines PGRE edited since the last check carry a correction
        edited = [r for r in rows if not since or str(r.get('write_date') or '')[:19].replace('T', ' ') > since]
        bound = {b.pgre_id: b.vps_id for b in self.binding_model.search([
            ('model', '=', 'account.move.line'), ('vps_id', 'in', move.line_ids.ids)])}
        lines = move.line_ids.filtered(lambda l: l.display_type not in ('line_section', 'line_note'))
        bal = lambda value: round(value or 0.0, 2)  # noqa: E731
        src_count = {}
        for row in rows:
            key = bal((row.get('debit') or 0) - (row.get('credit') or 0))
            src_count[key] = src_count.get(key, 0) + 1
        fixed, review = [], []
        for row in edited:
            key = bal((row.get('debit') or 0) - (row.get('credit') or 0))
            line = lines.browse(bound[row['id']]) if row['id'] in bound else None
            if line is None:
                # unbound copy: pair by amount, only when the amount is unique on both sides
                same = lines.filtered(lambda l, k=key: bal(l.balance) == k)
                line = same if len(same) == 1 and src_count[key] == 1 else None
            if not line:
                review.append('line %s (%s) has no single local twin' % (row['id'], key))
                continue
            if bal(line.balance) != key:
                review.append('line %s amount %s in PGRE, %s here' % (row['id'], key, bal(line.balance)))
                continue
            account = self.resolve_account(row.get('account_id'), company=move.company_id)
            if not account or account == line.account_id:
                continue
            src_name = _split_code(row['account_id'][1] if isinstance(row.get('account_id'), (list, tuple)) else '')[1]
            if norm_key(account.name) != norm_key(src_name):
                review.append('line %s: PGRE account %r maps to %r, names differ' % (row['id'], src_name, account.name))
                continue
            if norm_key(line.account_id.name) == norm_key(account.name):
                # two local accounts with one name (migration twins): not a PGRE correction
                review.append('line %s on twin account %r (%s vs %s), not moved'
                              % (line.id, account.name, line.account_id.id, account.id))
                continue
            if line.matching_number or line.reconciled or {line.account_id.account_type, account.account_type} \
                    & {'asset_receivable', 'liability_payable'}:
                review.append('line %s account %s -> %s not applied: receivable/payable or matched'
                              % (line.id, line.account_id.name, account.name))
                continue
            fixed.append((line, account))
        partner = self.find_partner(record.get('partner_id'))
        if partner and move.partner_id and partner != move.partner_id:
            review.append('partner %s in PGRE, %s here' % (partner.name, move.partner_id.name))
        verb = 'Would move' if self.dry_run else 'Moved'
        for line, account in fixed:
            self._log('write', '%s %s line %s from %s to %s (pgre #%s, %s).'
                      % (verb, move.name, line.id, line.account_id.name, account.name, pgre_id,
                         record.get('name')),
                      model='account.move', pgre_id=pgre_id, vps_id=move.id,
                      payload={'line': line.id, 'from': line.account_id.id, 'to': account.id})
            if not self.dry_run:
                line.write({'account_id': account.id})
        if review:
            if binding and not self.dry_run:
                binding.state = 'needs_review'
            self._log('conflict', 'PGRE posted change on %s (pgre #%s, %s) needs review: %s'
                      % (move.name, pgre_id, record.get('name'), '; '.join(review)),
                      model='account.move', pgre_id=pgre_id, vps_id=move.id)
        return 'updated' if fixed else 'skipped'

    def line_diff_note(self, record, move):
        """Dry-run note about what line syncing would do."""
        if move.state != 'draft':
            return ' (posted move: lines left untouched)'
        line_bindings = self.binding_model.search([
            ('model', '=', 'account.move.line'),
            ('vps_id', 'in', move.line_ids.ids)])
        source_ids = self.source_line_ids(record)
        if not line_bindings and source_ids:
            return ' (legacy draft move: %d line(s) would be rebuilt)' % len(source_ids)
        bound = {b.pgre_id for b in line_bindings}
        new_ids = [i for i in source_ids if i not in bound]
        removed = [b for b in line_bindings if b.pgre_id not in source_ids]
        note = ''
        if new_ids:
            note += ' +%d new line(s)' % len(new_ids)
        if removed:
            note += ' -%d removed line(s)' % len(removed)
        return note or ''


# re-export for the composed applier's internal callers
__all__ = ['MoveMixin', 'POSTED_LINE_DRIFT']
