"""Hourly proof that this database mirrors pgre.odoo.com (owner, 15 Dec 2026:
PGRE is the source of truth for receipts, entries, invoices and allocations).

The sync poller follows a write_date cursor, so a record written on PGRE while
no cursor covered it (e.g. PBNK12/2026/00174, created between the bulk load and
the first poll) is never fetched, and an allocation made on PGRE after a
receipt was copied never arrives. This check compares the full id sets instead
and repairs from PGRE through the sync's own applier and bindings.
"""
import collections
import logging

from odoo import api, fields, models

from odoo.addons.sgc_pgre_sync.services import specs
from odoo.addons.sgc_pgre_sync.services.applier import PgreApplier

_logger = logging.getLogger(__name__)

LIVE = ('posted', 'in_process', 'paid')
LIQUIDITY = ('asset_cash', 'asset_bank', 'liability_credit_card')
# ponytail: repair caps per run; a bigger gap means something systemic broke
# and a person should look before thousands of entries are rewritten.
MAX_RECORD_REPAIRS = 200
MAX_ALLOCATION_MOVES = 300
LOG_LIMIT = 50


class PgreMirrorGuard(models.AbstractModel):
    _name = 'pgre.mirror.guard'
    _description = 'PGRE mirror check'

    # ------------------------------------------------------------------ helpers
    def _log(self, action, summary, model=None, pgre_id=0, vps_id=0, payload=None):
        self.env['pgre.sync.log'].log(model=model, pgre_id=pgre_id, vps_id=vps_id, action=action,
                                      dry_run=False, summary=summary, payload=payload)

    def _fetch(self, remote, model, fields_, domain=None):
        return {r['id']: r for r in remote.search_read(model, domain or [], fields_, order='id', batch=1000,
                                                       context={'active_test': False})}

    def _idmap(self, model, prefix):
        """pgre id -> local id: bulk-load xmlids, overridden by sync bindings."""
        cr = self.env.cr
        found = {}
        cr.execute("SELECT name, res_id FROM ir_model_data WHERE module='pgre_master' AND model=%s", (model,))
        for name, res_id in cr.fetchall():
            if name.startswith(prefix) and name[len(prefix):].isdigit():
                found[int(name[len(prefix):])] = res_id
        cr.execute("SELECT pgre_id, vps_id FROM pgre_sync_binding WHERE model=%s AND vps_id IS NOT NULL "
                   "AND state <> 'deleted_source'", (model,))
        found.update(dict(cr.fetchall()))
        return found

    # ------------------------------------------------------------------ records
    def _snapshot(self, remote):
        cr = self.env.cr
        src_pay = self._fetch(remote, 'account.payment', ['name', 'date', 'amount', 'state', 'move_id', 'write_date'])
        src_move = self._fetch(remote, 'account.move', ['name', 'date', 'amount_total', 'state', 'move_type',
                                                        'partner_id', 'write_date'])
        pay_map = self._idmap('account.payment', 'payment_')
        move_map = self._idmap('account.move', 'move_')
        cr.execute('SELECT id, move_id FROM account_payment')
        local_pay_move = dict(cr.fetchall())
        pay_moves = set()
        for pid, row in src_pay.items():
            if row['move_id']:
                pay_moves.add(row['move_id'][0])
                if pid in pay_map and local_pay_move.get(pay_map[pid]):
                    move_map.setdefault(row['move_id'][0], local_pay_move[pay_map[pid]])
        cr.execute('SELECT id, date, amount, state FROM account_payment')
        loc_pay = {r[0]: r for r in cr.fetchall()}
        cr.execute('SELECT id, date, amount_total, state, name, move_type, origin_payment_id FROM account_move')
        loc_move = {r[0]: r for r in cr.fetchall()}
        return src_pay, src_move, pay_moves, pay_map, move_map, loc_pay, loc_move

    def _compare(self, src, mapping, local, amount_key):
        """Return (match count, missing ids, drift {id: reason})."""
        match, missing, drift = 0, [], {}
        for sid, row in src.items():
            live = row['state'] in LIVE
            loc = local.get(mapping.get(sid))
            if not loc:
                if live:
                    missing.append(sid)
                else:
                    match += 1  # draft/cancelled on PGRE and absent here: agrees
                continue
            loc_live = loc[3] in LIVE
            reason = ''
            if live != loc_live:
                reason = 'state PGRE %s / mirror %s' % (row['state'], loc[3])
            elif live and abs((row[amount_key] or 0.0) - float(loc[2] or 0.0)) >= 0.01:
                reason = 'amount PGRE %s / mirror %s' % (row[amount_key], loc[2])
            elif live and str(row['date']) != str(loc[1]):
                reason = 'date PGRE %s / mirror %s' % (row['date'], loc[1])
            if reason:
                drift[sid] = reason
            else:
                match += 1
        return match, missing, drift

    def _bind_twin(self, row, move_map, loc_move):
        """A mirror invoice/entry with PGRE's number, type and amount that no
        PGRE record claims yet is the same document: bind it, do not copy it."""
        claimed = set(move_map.values())
        for lid, loc in loc_move.items():
            if (lid not in claimed and loc[4] == row['name'] and loc[5] == row['move_type']
                    and loc[3] in LIVE and abs(float(loc[2] or 0) - (row['amount_total'] or 0)) < 0.01):
                self.env['pgre.sync.binding'].bind('account.move', row['id'], lid, row['write_date'])
                move_map[row['id']] = lid
                return lid
        return False

    def _reapply(self, applier, remote, model, pgre_id):
        binding = self.env['pgre.sync.binding'].get_binding(model, pgre_id)
        rows = list(remote.search_read(model, [('id', '=', pgre_id)], specs.source_fields(model),
                                       context=specs.source_context(model)))
        if not rows:
            return False
        source_state = rows[0].get('state')
        record = self.env[model].browse(binding.vps_id) if binding and binding.vps_id else None
        if model == 'account.move' and record and record.state != 'draft' and source_state == 'posted':
            # The applier leaves posted lines alone; PGRE changed them, so the
            # mirror copy is reopened, rewritten from PGRE and posted again.
            record.line_ids.remove_move_reconcile()
            record.button_draft()
        if binding:
            binding.write({'source_write_date': False})
        applier.apply_records(model, rows)
        binding = self.env['pgre.sync.binding'].get_binding(model, pgre_id)
        if model == 'account.move' and binding and binding.vps_id:
            record = self.env[model].browse(binding.vps_id)
            if source_state == 'posted' and record.state == 'draft':
                self._copy_line_accounts(remote, pgre_id, record)
                record.action_post()
            elif source_state == 'cancel' and record.state != 'cancel':
                record.button_cancel()
        return bool(binding and binding.vps_id)

    def _copy_line_accounts(self, remote, pgre_id, move):
        """Odoo re-derives an invoice's receivable account from the partner on
        posting; PGRE's line account wins (INV/2027/00024 came back on 120001
        VAT Receivable while PGRE books it on 120002)."""
        accounts = self._idmap('account.account', 'account_')
        pool = list(remote.search_read('account.move.line', [('move_id', '=', pgre_id)],
                                       ['account_id', 'debit', 'credit']))
        for line in move.line_ids:
            for row in pool:
                if abs(row['debit'] - line.debit) < 0.01 and abs(row['credit'] - line.credit) < 0.01:
                    target = accounts.get(row['account_id'][0])
                    if target and line.account_id.id != target:
                        line.account_id = target
                    pool.remove(row)
                    break

    # -------------------------------------------------------------------- lines
    def _line_drift(self, remote, move_map):
        """PGRE ids of posted entries whose lines (account, debit, credit) differ
        here: PGRE reclassifies posted entries (72 found on 15 Dec 2026), and
        totals alone do not show it."""
        accounts = self._idmap('account.account', 'account_')
        src = collections.defaultdict(collections.Counter)
        for row in remote.search_read('account.move.line', [('parent_state', '=', 'posted')],
                                      ['move_id', 'account_id', 'debit', 'credit'], order='id', batch=2000):
            if row['account_id']:
                src[row['move_id'][0]][(accounts.get(row['account_id'][0], -row['account_id'][0]),
                                        round(row['debit'], 2), round(row['credit'], 2))] += 1
        loc = collections.defaultdict(collections.Counter)
        self.env.cr.execute("SELECT l.move_id, l.account_id, round(l.debit, 2), round(l.credit, 2) "
                            "FROM account_move_line l JOIN account_move m ON m.id = l.move_id "
                            "WHERE m.state = 'posted' AND l.account_id IS NOT NULL")
        for move_id, account_id, debit, credit in self.env.cr.fetchall():
            loc[move_id][(account_id, float(debit), float(credit))] += 1
        return [pid for pid, lines in src.items() if pid in move_map and loc.get(move_map[pid]) != lines]

    def _repair_lines(self, applier, remote, pgre_id, move_map):
        move = self.env['account.move'].browse(move_map[pgre_id])
        if not move.origin_payment_id:
            return self._reapply(applier, remote, 'account.move', pgre_id)
        # A payment's entry is rebuilt by Odoo from the payment; only PGRE's
        # line accounts are copied onto it.
        move = move.with_context(skip_account_move_synchronization=True)
        move.line_ids.remove_move_reconcile()
        move.button_draft()
        self._copy_line_accounts(remote, pgre_id, move)
        move.action_post()
        return True

    # -------------------------------------------------------------- allocations
    def _allocations(self, remote, move_map):
        """{(pgre debit move, pgre credit move): amount} on both sides; a mirror
        move with no PGRE source is keyed 'L<local id>'."""
        partials = list(remote.search_read('account.partial.reconcile', [],
                                           ['debit_move_id', 'credit_move_id', 'amount'], order='id', batch=2000))
        line_ids = sorted({p['debit_move_id'][0] for p in partials} | {p['credit_move_id'][0] for p in partials})
        src_line = {}
        for start in range(0, len(line_ids), 1000):
            for row in remote.read('account.move.line', line_ids[start:start + 1000],
                                   ['move_id', 'account_id', 'debit', 'credit']):
                src_line[row['id']] = row
        src = collections.defaultdict(float)
        for p in partials:
            src[(src_line[p['debit_move_id'][0]]['move_id'][0],
                 src_line[p['credit_move_id'][0]]['move_id'][0])] += p['amount']
        rev = {v: k for k, v in move_map.items()}
        self.env.cr.execute('SELECT dl.move_id, cl.move_id, pr.amount FROM account_partial_reconcile pr '
                            'JOIN account_move_line dl ON dl.id = pr.debit_move_id '
                            'JOIN account_move_line cl ON cl.id = pr.credit_move_id')
        loc = collections.defaultdict(float)
        for dm, cm, amount in self.env.cr.fetchall():
            loc[(rev.get(dm, 'L%s' % dm), rev.get(cm, 'L%s' % cm))] += float(amount)
        diff = {k for k in set(src) | set(loc) if abs(src.get(k, 0.0) - loc.get(k, 0.0)) >= 0.01}
        return partials, src_line, src, loc, diff

    def _local_line(self, src_row, move_map, account_map):
        move_id = move_map.get(src_row['move_id'][0])
        if not move_id:
            return self.env['account.move.line']
        lines = self.env['account.move'].browse(move_id).line_ids.filtered(
            lambda l: not l.reconciled
            and (l.debit > 0) == (src_row['debit'] > 0)
            and l.account_id.id == account_map.get(src_row['account_id'][0], l.account_id.id)
            and l.account_id.account_type not in LIQUIDITY)
        return lines[:1]

    def _replay(self, partials, src_line, diff, move_map, account_map):
        """Unreconcile the mirror moves whose allocations differ and replay
        PGRE's partials on them in PGRE order (each pair reconciles the smaller
        open amount, as it did on PGRE)."""
        pgre_moves = {m for key in diff for m in key if isinstance(m, int)}
        local_moves = {move_map[m] for m in pgre_moves if m in move_map}
        local_moves |= {int(m[1:]) for key in diff for m in key if isinstance(m, str)}
        if len(local_moves) > MAX_ALLOCATION_MOVES:
            self._log('conflict', 'Mirror check: %d moves have allocations unlike PGRE (cap %d); '
                      'not replayed, needs a person.' % (len(local_moves), MAX_ALLOCATION_MOVES))
            return 0
        moves = self.env['account.move'].browse(sorted(local_moves)).exists()
        moves.line_ids.filtered(lambda l: l.account_id.account_type not in LIQUIDITY).remove_move_reconcile()
        replayed = 0
        for p in partials:
            d_row, c_row = src_line[p['debit_move_id'][0]], src_line[p['credit_move_id'][0]]
            if d_row['move_id'][0] not in pgre_moves and c_row['move_id'][0] not in pgre_moves:
                continue
            debit = self._local_line(d_row, move_map, account_map)
            credit = self._local_line(c_row, move_map, account_map)
            if not debit or not credit or debit.account_id != credit.account_id:
                continue
            with self.env.cr.savepoint():
                (debit | credit).reconcile()
                replayed += 1
        return replayed

    # --------------------------------------------------------------------- main
    @api.model
    def check(self, repair=True):
        runner = self.env['pgre.sync.runner'].search([], limit=1)
        remote = runner._build_remote()
        remote.authenticate()
        applier = PgreApplier(self.env, remote, dry_run=False)
        src_pay, src_move, pay_moves, pay_map, move_map, loc_pay, loc_move = self._snapshot(remote)
        entries = {k: v for k, v in src_move.items() if k not in pay_moves}
        pay = self._compare(src_pay, pay_map, loc_pay, 'amount')
        mov = self._compare(entries, move_map, loc_move, 'amount_total')
        repaired = collections.Counter()
        unresolved = []

        if repair:
            todo = [('account.payment', i, 'missing') for i in pay[1]] + \
                   [('account.move', i, 'missing') for i in mov[1]] + \
                   [('account.payment', i, r) for i, r in pay[2].items()] + \
                   [('account.move', i, r) for i, r in mov[2].items()]
            if len(todo) > MAX_RECORD_REPAIRS:
                self._log('conflict', 'Mirror check: %d records differ from PGRE (cap %d); not repaired, '
                          'needs a person.' % (len(todo), MAX_RECORD_REPAIRS))
                todo = []
            for model, pgre_id, reason in todo:
                try:
                    with self.env.cr.savepoint():
                        if reason == 'missing' and model == 'account.move' and \
                                self._bind_twin(entries[pgre_id], move_map, loc_move):
                            repaired['bound'] += 1
                            continue
                        if self._reapply(applier, remote, model, pgre_id):
                            repaired['missing' if reason == 'missing' else 'drift'] += 1
                        else:
                            unresolved.append('%s #%s %s: not mirrored' % (model, pgre_id, reason))
                except Exception as exc:
                    unresolved.append('%s #%s %s: %s' % (model, pgre_id, reason, str(exc)[:200]))
            if todo:  # records changed: rebuild the picture before allocations
                src_pay, src_move, pay_moves, pay_map, move_map, loc_pay, loc_move = self._snapshot(remote)
                entries = {k: v for k, v in src_move.items() if k not in pay_moves}
                pay = self._compare(src_pay, pay_map, loc_pay, 'amount')
                mov = self._compare(entries, move_map, loc_move, 'amount_total')

        line_drift = self._line_drift(remote, move_map)
        if repair and line_drift:
            if len(line_drift) > MAX_RECORD_REPAIRS:
                self._log('conflict', 'Mirror check: %d entries have lines unlike PGRE (cap %d); not repaired, '
                          'needs a person.' % (len(line_drift), MAX_RECORD_REPAIRS))
            else:
                for pgre_id in line_drift:
                    try:
                        with self.env.cr.savepoint():
                            if self._repair_lines(applier, remote, pgre_id, move_map):
                                repaired['lines'] += 1
                    except Exception as exc:
                        unresolved.append('account.move #%s lines: %s' % (pgre_id, str(exc)[:200]))
                self.env.flush_all()
                line_drift = self._line_drift(remote, move_map)

        partials, src_line, src_alloc, loc_alloc, diff = self._allocations(remote, move_map)
        if repair and diff:
            account_map = self._idmap('account.account', 'account_')
            repaired['allocations'] = self._replay(partials, src_line, diff, move_map, account_map)
            self.env.flush_all()
            partials, src_line, src_alloc, loc_alloc, diff = self._allocations(remote, move_map)

        # Mirror-only live documents (no PGRE source): reported, never deleted here.
        claimed_pay, claimed_move = set(pay_map.values()), set(move_map.values())
        extra = [('account.payment', i) for i, r in loc_pay.items() if i not in claimed_pay and r[3] in LIVE]
        extra += [('account.move', i) for i, r in loc_move.items()
                  if i not in claimed_move and not r[6] and r[3] in LIVE]

        for pgre_id, reason in list(pay[2].items())[:LOG_LIMIT]:
            unresolved.append('account.payment #%s: %s' % (pgre_id, reason))
        for pgre_id, reason in list(mov[2].items())[:LOG_LIMIT]:
            unresolved.append('account.move #%s %s: %s' % (pgre_id, entries[pgre_id]['name'], reason))
        unresolved += ['account.payment #%s missing on mirror' % i for i in pay[1][:LOG_LIMIT]]
        unresolved += ['account.move #%s %s missing on mirror' % (i, entries[i]['name']) for i in mov[1][:LOG_LIMIT]]
        unresolved += ['account.move #%s %s: lines differ from PGRE' % (i, src_move[i]['name'])
                       for i in line_drift[:LOG_LIMIT]]
        for key in sorted(diff, key=str)[:LOG_LIMIT]:
            unresolved.append('allocation %s -> %s: PGRE %.2f / mirror %.2f' % (
                key[0], key[1], src_alloc.get(key, 0.0), loc_alloc.get(key, 0.0)))
        for model, local_id in extra[:LOG_LIMIT]:
            unresolved.append('%s local #%s exists only on the mirror' % (model, local_id))

        ok = not (pay[1] or pay[2] or mov[1] or mov[2] or line_drift or diff or extra)
        summary = ('Mirror check %s: receipts %d/%d match, entries %d/%d match, allocations %d/%d match; '
                   'repaired %s; differences left: %d missing, %d drift, %d entry lines, %d allocations, '
                   '%d mirror-only.'
                   % ('OK' if ok else 'DIFFERENCES', pay[0], len(src_pay), mov[0], len(entries),
                      len(set(src_alloc) | set(loc_alloc)) - len(diff), len(set(src_alloc) | set(loc_alloc)),
                      dict(repaired) or 'nothing', len(pay[1]) + len(mov[1]), len(pay[2]) + len(mov[2]),
                      len(line_drift), len(diff), len(extra)))
        self._log('info' if ok else 'conflict', summary, payload={'unresolved': unresolved})
        _logger.info(summary)
        return {'ok': ok, 'summary': summary, 'unresolved': unresolved, 'repaired': dict(repaired)}

    @api.model
    def cron_check(self):
        repair = self.env['ir.config_parameter'].sudo().get_param('pgre_mirror_guard.repair', '1') == '1'
        try:
            self.sudo().check(repair=repair)
        except Exception as exc:
            _logger.exception('PGRE mirror check failed')
            self.env.cr.rollback()
            self._log('error', 'Mirror check crashed: %s' % str(exc)[:500])
        return True
