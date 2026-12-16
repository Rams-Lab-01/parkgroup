"""PGRE Sync applier: account.payment paths."""

import json

from .applier_base import DependencyMissing, m2o, source_write_date_str

#: Odoo 19 dropped account.payment's 'posted' state in favour of 'in_process'
#: (posting) and 'paid' (fully reconciled). The source uses the same vocabulary,
#: so matching on the old 'posted' silently left every receipt in draft.
POSTED_SOURCE_STATES = ('posted', 'in_process', 'paid')
POSTED_LOCAL_STATES = ('in_process', 'paid', 'posted')
CANCELLED_SOURCE_STATES = ('cancel', 'canceled', 'cancelled')


class PaymentMixin:
    """Create/update/state handling for account.payment."""

    # -- entry point -------------------------------------------------------
    def apply_payment(self, record, binding):
        outcome = self._apply_payment(record, binding)
        if outcome in ('created', 'updated'):
            # PGRE knows which document this receipt settles; copy that
            # allocation instead of guessing locally (Phase B).
            self.match_allocations(record.get('id'))
        return outcome

    def _apply_payment(self, record, binding):
        tag = self.company_tag(record.get('company_id'))
        vals = self.payment_vals(record, tag)
        source_state = record.get('state') or 'draft'
        if not binding:
            existing = self.find_equivalent_move(record, vals)
            if existing:
                return self.skip_as_imported_move(record, existing, vals)
            existing = self.find_equivalent_payment(record, vals)
            if existing:
                return self.bind_existing_payment(record, existing)
            twin = self.find_recreated_twin(record, vals)
            if twin:
                return self.park_recreated_twin(record, twin)
            self.create_payment(record, vals, tag, source_state)
            return 'created'
        # A binding whose vps_id is not a live account.payment (deleted, or
        # anchored on a raw account.move from a bulk import) must not be
        # rebuilt blindly: create_payment would book the receipt a second time.
        # Re-check for an already-booked journal entry / migrated payment first.
        if not self.env['account.payment'].sudo().browse(binding.vps_id).exists():
            existing = self.find_equivalent_move(record, vals)
            if existing:
                return self.skip_as_imported_move(record, existing, vals)
            existing = self.find_equivalent_payment(record, vals)
            if existing:
                return self.bind_existing_payment(record, existing)
            twin = self.find_recreated_twin(record, vals)
            if twin:
                return self.park_recreated_twin(record, twin)
        return self.update_payment(record, binding, vals, source_state)

    # -- cancel-then-recreate guard (A4) -----------------------------------
    def find_recreated_twin(self, record, vals):
        """A local payment for the same cash whose own PGRE twin was cancelled.

        PGRE cancels a payment and issues a new one (new id, new number), so the
        legacy name no longer matches and every duplicate guard passes: the poll
        then books the same cash twice. Same company + partner + amount + date +
        type, and the local row is cancelled or its binding is
        deleted_source/needs_review.
        """
        Payment = self.env['account.payment'].sudo()
        amount = vals.get('amount') or 0.0
        if amount <= 0:
            return Payment.browse()
        domain = [
            ('company_id', '=', vals.get('company_id')),
            ('payment_type', '=', vals.get('payment_type') or 'inbound'),
            ('amount', '=', amount),
        ]
        if vals.get('partner_id'):
            domain.append(('partner_id', '=', vals['partner_id']))
        if vals.get('date'):
            domain.append(('date', '=', vals['date']))
        for payment in Payment.search(domain, limit=50):
            if payment.state in CANCELLED_SOURCE_STATES:
                return payment
            binding = self.binding_model.for_vps('account.payment', payment.id)
            if binding and binding.state in ('deleted_source', 'needs_review'):
                return payment
        return Payment.browse()

    def park_recreated_twin(self, record, twin):
        """Park a cancel-then-recreate instead of booking the cash twice.

        Deliberately creates no binding: a binding anchored on the cancelled
        twin would make the engine adopt it as the mirror of the new source and
        overwrite/cancel it on the next poll. The park is logged as 'Parked %',
        which the poll retries every cycle until a human resolves it.
        """
        self._log('conflict',
                  'Parked account.payment pgre #%s (%s %s %s): the same cash is already '
                  'booked locally as %s (vps #%s, state=%s) whose PGRE twin was '
                  'cancelled - decide by hand which one is real.'
                  % (record.get('id'), record.get('payment_type'), record.get('amount'),
                     record.get('date'), twin.name or twin.id, twin.id, twin.state),
                  model='account.payment', pgre_id=record.get('id'), vps_id=twin.id)
        return 'parked'

    # -- duplicate guard ---------------------------------------------------
    def find_equivalent_move(self, record, vals):
        """Return a local journal entry already carrying this payment, if any.

        The bulk migration booked incoming receipts as raw ``account.move``
        entries instead of ``account.payment`` records, under new local
        numbers; the legacy payment name survives only in the entry's name
        suffix or its ``Old Name:`` ref. Without this guard every such payment
        is created again on the poll - double-booking real cash. Match is on
        legacy name + company + partner + amount (journals are excluded: the
        migration remapped them), via ``find_migrated_twin``.
        """
        # The move path may already have mirrored this payment's own journal
        # entry (before it learnt to skip those); creating the payment too
        # would book the receipt twice.
        move_id = m2o(record.get('move_id'))
        mirror = move_id and self.binding_model.get_binding('account.move', move_id)
        if mirror:
            move = self.env['account.move'].sudo().browse(mirror.vps_id).exists()
            if not move:
                raise DependencyMissing(
                    'Its journal entry (pgre #%s) is bound to a deleted local move %s; '
                    'decide by hand' % (move_id, mirror.vps_id),
                    model='account.payment', pgre_id=record.get('id'))
            return move
        amount = vals.get('amount') or 0.0
        if amount <= 0:
            return self.env['account.move'].sudo().browse()
        return self.find_migrated_twin(
            record.get('name'), vals.get('company_id'), ('entry',),
            partner_id=vals.get('partner_id'), amount=amount)

    def find_equivalent_payment(self, record, vals):
        """Return an existing account.payment already carrying this receipt.

        ``find_equivalent_move`` only sees raw journal entries. The bulk
        migration also loaded receipts as real ``account.payment`` records, so
        a binding that had lost its target (or a first poll without a binding)
        booked a second payment for real cash: PBNK12/2026/00225 duplicated
        PBNK12/2026/00089 for Park Residency 510 on 9 Nov 2026. Match on the
        legacy name (kept in the payment's memo / move ref), company, partner,
        amount and date. Never steal a payment already bound to another
        source, and never guess when the legacy name is absent.
        """
        Payment = self.env['account.payment'].sudo()
        amount = vals.get('amount') or 0.0
        legacy_name = (record.get('name') or '').strip()
        if amount <= 0 or not legacy_name:
            return Payment.browse()
        domain = [
            ('company_id', '=', vals.get('company_id')),
            ('payment_type', '=', vals.get('payment_type') or 'inbound'),
            ('state', 'not in', ('cancel', 'cancelled')),
            ('amount', '=', amount),
        ]
        partner_id = vals.get('partner_id')
        if partner_id:
            domain.append(('partner_id', '=', partner_id))
        date = vals.get('date')
        if date:
            domain.append(('date', '=', date))
        for payment in Payment.search(domain, limit=50):
            if self.binding_model.search_count([
                    ('model', '=', 'account.payment'),
                    ('vps_id', '=', payment.id)]):
                continue
            haystack = ' '.join(filter(None, [
                payment.name or '',
                payment.memo or '',
                payment.move_id.ref or '',
                payment.move_id.name or '',
            ])).lower()
            if legacy_name.lower() in haystack:
                return payment
        return Payment.browse()

    def bind_existing_payment(self, record, payment):
        """Bind the source receipt to the local payment and skip creation."""
        binding = self.binding_model.bind(
            'account.payment', record.get('id'), payment.id,
            source_write_date_str(record))
        binding.write({'mirror_snapshot': json.dumps(self.mirror_snapshot(payment))})
        self._log(
            'skip',
            'account.payment (pgre #%s, %s %s %s) already exists as %s; '
            'bound instead of creating a duplicate.'
            % (record.get('id'), payment.payment_type, payment.amount,
               payment.date, payment.name),
            model='account.payment', pgre_id=record.get('id'),
            vps_id=payment.id)
        return 'skipped'

    def skip_as_imported_move(self, record, move, vals):  # noqa: ARG002
        """Report a payment already present as a journal entry.

        Deliberately does NOT create a binding: vps_id is read back as an
        account.payment id, so a move-anchored binding would be treated as
        dangling and rebuilt on the next poll - recreating the duplicate this
        guard exists to prevent. The payment is accounted for; it is simply not
        reachable through this binding table, so it is skipped, not synced.
        """
        self._log('skip',
                  'account.payment (pgre #%s, %s %s %s) already booked as '
                  'account.move %s (%s); not creating a duplicate payment.'
                  % (record.get('id'), vals.get('payment_type'), vals.get('amount'),
                     vals.get('date'), move.id, move.name),
                  model='account.payment', pgre_id=record.get('id'), vps_id=move.id)
        return 'skipped'

    def payment_vals(self, record, tag):
        partner = self.resolve_partner(record.get('partner_id'))
        company = self.resolve_company(record.get('company_id'))
        ptype = record.get('payment_type') or 'inbound'
        journal = self.resolve_journal(record.get('journal_id'), company=company,
                                       jtype=('bank', 'cash', 'credit'))
        if journal.company_id != company:
            raise DependencyMissing(
                'Journal %s belongs to %s but the payment company is %s'
                % (journal.code, journal.company_id.display_name, company.display_name),
                model='account.payment', pgre_id=record.get('id'))
        vals = {
            'payment_type': ptype,
            'partner_type': record.get('partner_type') or 'customer',
            'date': record.get('date'),
            'journal_id': journal.id,
            'amount': record.get('amount') or 0.0,
            'company_id': company.id,
        }
        if partner:
            vals['partner_id'] = partner.id
        if record.get('currency_id'):
            vals['currency_id'] = self.resolve_currency(record['currency_id']).id
        if record.get('memo'):
            vals['memo'] = self.prefixed(tag, record['memo'])
        if record.get('ref'):
            vals['ref'] = record['ref']
        if record.get('destination_account_id'):
            try:
                vals['destination_account_id'] = self.resolve_account(
                    record['destination_account_id'], company=company).id
            except DependencyMissing as exc:
                self._log('conflict', '%s; the payment keeps its default counterpart account.'
                          % exc, model='account.payment', pgre_id=record.get('id'))
        vals.update(self.unit_vals(record))
        return vals

    def create_payment(self, record, vals, tag, source_state):  # noqa: ARG002
        pgre_id = record.get('id')
        payment_vals = dict(vals)
        if self.dry_run:
            self._log('create', 'Would create account.payment (pgre #%s, %s %s %s, '
                      'state=%s).' % (pgre_id, payment_vals.get('partner_type'),
                                      payment_vals.get('amount'),
                                      payment_vals.get('date'), source_state),
                      model='account.payment', pgre_id=pgre_id, payload=record)
            return 'created'
        payment = self.env['account.payment'].create(payment_vals)
        binding = self.binding_model.bind(
            'account.payment', pgre_id, payment.id,
            __import__('odoo.addons.sgc_pgre_sync.services.applier_base', fromlist=['source_write_date_str']).source_write_date_str(
                record))
        self.finalize_payment_state(record, binding, payment, pgre_id, source_state,
                                    created=True)
        return 'created'

    def update_payment(self, record, binding, vals, source_state):
        pgre_id = record.get('id')
        payment = self.env['account.payment'].browse(binding.vps_id)
        if not payment.exists():
            self._log('info', 'Binding pgre #%s points at a missing VPS payment; '
                      'recreating.' % pgre_id, model='account.payment', pgre_id=pgre_id)
            if not self.dry_run:
                binding.unlink()
            self.create_payment(record, vals,
                                self.company_tag(record.get('company_id')),
                                source_state)
            return 'created'
        self.conflict_guard(binding, payment)
        if source_state == 'draft' and payment.state in POSTED_LOCAL_STATES:
            # A2: the source went back to draft. Nothing at all may be written to
            # the posted mirror (header fields included) - flag it and stop.
            if not self.dry_run and binding.state != 'conflict':
                binding.state = 'needs_review'
            self._log('conflict', 'Source payment pgre #%s went back to draft while '
                      'VPS copy %s is posted - nothing written, needs review.'
                      % (pgre_id, payment.name or payment.id),
                      model='account.payment', pgre_id=pgre_id, vps_id=payment.id)
            return 'parked'
        self.fill_blank_unit(payment, vals)
        if payment.state != 'draft':
            # Odoo refuses to re-point the journal items of a posted payment.
            vals.pop('destination_account_id', None)
        if self.dry_run:
            changed = self.changed_fields(payment, vals)
            if changed:
                self._log('write', 'Would update account.payment %s (pgre #%s): %s'
                          % (payment.name or payment.id, pgre_id, ', '.join(changed)),
                          model='account.payment', pgre_id=pgre_id, vps_id=payment.id)
                outcome = 'updated'
            else:
                self._log('skip', 'account.payment %s (pgre #%s) already in sync.'
                          % (payment.name or payment.id, pgre_id),
                          model='account.payment', pgre_id=pgre_id, vps_id=payment.id)
                outcome = 'skipped'
            self.payment_state_log_only(record, payment, source_state)
            return outcome
        changed = self.changed_fields(payment, vals)
        if changed:
            payment.write({k: vals[k] for k in changed})
        mutated = self.finalize_payment_state(record, binding, payment, pgre_id,
                                              source_state, created=False,
                                              changed=changed)
        if not payment.exists():
            return 'deleted'  # cancelled at source, draft mirror removed
        return 'updated' if (changed or mutated) else 'skipped'

    def finalize_payment_state(self, record, binding, payment, pgre_id, source_state,
                               created=False, changed=None):
        """Applies state transitions; preserves an existing 'conflict' flag.
        Returns True when a transition mutated the record."""
        from odoo import fields
        from odoo.addons.sgc_pgre_sync.services.applier_base import source_write_date_str
        mutated = False
        if source_state in POSTED_SOURCE_STATES and payment.state == 'draft':
            payment.action_post()
            self.adopt_source_number(payment.move_id, record.get('name'), 'account.payment', pgre_id)
            mutated = True
            self._log('post', 'Posted account.payment %s (pgre #%s).'
                      % (payment.name, pgre_id),
                      model='account.payment', pgre_id=pgre_id, vps_id=payment.id)
            self.stamp_pgre_people(record, payment)
        elif source_state in CANCELLED_SOURCE_STATES:
            if payment.state == 'draft' and not created:
                if not self.dry_run:
                    binding.unlink()
                    payment.unlink()
                self._log('delete', 'Source payment pgre #%s cancelled; draft mirror '
                          'removed.' % pgre_id,
                          model='account.payment', pgre_id=pgre_id, vps_id=payment.id)
                return True
            done = {'last_error': False,
                    'source_write_date': source_write_date_str(record),
                    'last_applied': fields.Datetime.now(),
                    'mirror_snapshot': json.dumps(self.mirror_snapshot(payment))}
            if binding.state not in ('conflict', 'needs_review'):
                done['state'] = 'synced'
            if payment.state in ('canceled', 'cancel', 'cancelled', 'rejected'):
                binding.write(done)
                self._log('skip', 'Source payment pgre #%s is cancelled and so is the VPS '
                          'copy %s.' % (pgre_id, payment.name or payment.id),
                          model='account.payment', pgre_id=pgre_id, vps_id=payment.id)
                return False
            if payment.state in POSTED_LOCAL_STATES and not self.is_applied(payment.move_id):
                # Not allocated to any invoice and not matched to the bank:
                # following the source loses nothing.
                name = payment.name or payment.id
                payment.action_draft()
                payment.action_cancel()
                binding.write(done)
                self._log('write', 'Source payment pgre #%s is cancelled; the VPS copy %s '
                          'had nothing applied to it and was cancelled too.' % (pgre_id, name),
                          model='account.payment', pgre_id=pgre_id, vps_id=payment.id)
                return True
            self._log('conflict', 'Source payment pgre #%s cancelled but VPS copy '
                      '(%s) is %s and is applied - left untouched, needs review.'
                      % (pgre_id, payment.name or '', payment.state),
                      model='account.payment', pgre_id=pgre_id, vps_id=payment.id)
            binding.state = 'needs_review'
            return True
        elif source_state == 'draft' and payment.state in POSTED_LOCAL_STATES and not created:
            binding.state = 'needs_review'
            self._log('conflict', 'Source payment pgre #%s went back to draft while '
                      'VPS copy is posted - needs review.' % pgre_id,
                      model='account.payment', pgre_id=pgre_id, vps_id=payment.id)
            return True
        action = 'create' if created else ('write' if changed else 'skip')
        summary = 'account.payment %s (pgre #%s)%s' % (
            payment.name or payment.id, pgre_id,
            ' fields: %s' % ', '.join(changed) if changed else '')
        self._log(action, summary, model='account.payment', pgre_id=pgre_id,
                  vps_id=payment.id)
        vals = {
            'source_write_date': source_write_date_str(record),
            'last_applied': fields.Datetime.now(),
            'last_error': False,
            'mirror_snapshot': json.dumps(self.mirror_snapshot(payment)),
        }
        if binding.state not in ('conflict', 'needs_review'):
            vals['state'] = 'synced'
        binding.write(vals)
        return mutated

    def payment_state_log_only(self, record, payment, source_state):
        pgre_id = record.get('id')
        if source_state in POSTED_SOURCE_STATES and payment.state == 'draft':
            self._log('post', 'Would post account.payment %s (pgre #%s).'
                      % (payment.name or payment.id, pgre_id),
                      model='account.payment', pgre_id=pgre_id, vps_id=payment.id)
        elif source_state in CANCELLED_SOURCE_STATES and payment.state in POSTED_LOCAL_STATES:
            if self.is_applied(payment.move_id):
                self._log('conflict', 'Source cancelled, VPS %s and applied (pgre #%s) - '
                          'would flag needs_review.' % (payment.state, pgre_id),
                          model='account.payment', pgre_id=pgre_id, vps_id=payment.id)
            else:
                self._log('write', 'Source cancelled (pgre #%s): would cancel the VPS copy '
                          '%s, nothing is applied to it.' % (pgre_id, payment.name or payment.id),
                          model='account.payment', pgre_id=pgre_id, vps_id=payment.id)
        elif source_state == 'draft' and payment.state in POSTED_LOCAL_STATES:
            self._log('conflict', 'Source back to draft while VPS posted (pgre #%s) - '
                      'would flag needs_review.' % pgre_id,
                      model='account.payment', pgre_id=pgre_id, vps_id=payment.id)

    def stamp_pgre_people(self, record, payment):
        """Owner rule 7 Dec 2026, for payments synced from now on: Prepared by is
        who created it on PGRE, Reviewed by and Approved by are who posted it there
        (the author of its 'action_post' message). PGRE users are matched by name;
        reading them never stops the sync."""
        if 'sgc_approved_by_id' not in payment._fields or payment.sgc_approved_by_id:
            return
        Users = self.env['res.users'].sudo().with_context(active_test=False)

        def user(m2o):
            name = m2o[1] if isinstance(m2o, (list, tuple)) and len(m2o) > 1 else ''
            return Users.search([('name', '=ilike', name)], limit=1) if name else Users.browse()
        try:
            posts = list(self.remote.search_read(
                'mail.message', [('model', '=', 'account.payment'), ('res_id', '=', record.get('id')),
                                 ('body', 'ilike', 'action_post')], ['author_id', 'date'], order='id desc'))
        except Exception as exc:  # noqa: BLE001 - the people are a nicety, the payment is not
            self._log('error', 'Could not read who posted pgre payment #%s: %s' % (record.get('id'), exc),
                      model='account.payment', pgre_id=record.get('id'), vps_id=payment.id)
            return
        vals = {}
        creator = user(record.get('create_uid'))
        if creator:
            vals.update(sgc_submitted_by_id=creator.id, sgc_submitted_on=record.get('create_date') or False)
            # the voucher's created by follows PGRE too
            self.env.cr.execute('UPDATE account_payment SET create_uid = %s WHERE id = %s', (creator.id, payment.id))
            if payment.move_id:
                self.env.cr.execute('UPDATE account_move SET create_uid = %s WHERE id = %s',
                                    (creator.id, payment.move_id.id))
        poster = user(posts[0].get('author_id')) if posts else Users.browse()
        if poster:
            vals.update(sgc_reviewed_by_id=poster.id, sgc_reviewed_on=posts[0].get('date') or False,
                        sgc_approved_by_id=poster.id, sgc_approved_on=posts[0].get('date') or False)
        if vals:
            payment.sudo().write(vals)
            payment.invalidate_recordset(['create_uid'])


__all__ = ['PaymentMixin']
