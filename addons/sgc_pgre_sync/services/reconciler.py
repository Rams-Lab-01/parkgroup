"""PGRE Sync reconciler: nightly key sweep for deletes and drift.

The poller's write_date cursor cannot see deletions. This sweep compares the
full set of source ids per watched model against the binding table and applies
the agreed delete policy:

- VPS mirror still a draft -> unlink the mirror and the binding.
- VPS mirror posted/confirmed -> never hard-delete; flag ``deleted_source``.
- Binding never applied (no vps_id) and gone at source -> drop the binding.
"""

import logging

from odoo import fields

from . import specs

_logger = logging.getLogger(__name__)

#: Owner rule (A6): cash/bank is never reconciled against a bank/cash-book line.
LIQUIDITY_TYPES = ('asset_cash', 'asset_bank', 'liability_credit_card')
#: A5 worklist cap per model; the sweep reports, it never cancels or unlinks.
SAME_KEY_LOG_LIMIT = 200


def liquidity_refusal(lines):
    """Reason these account.move.line rows may not be reconciled, else ''."""
    for line in lines:
        if line.account_id.account_type in LIQUIDITY_TYPES:
            return 'a cash/bank account is involved (%s)' % line.account_id.display_name
    return ''


def same_key_groups(env, model, limit=SAME_KEY_LOG_LIMIT):
    """Groups of live rows sharing company + partner + amount + date."""
    if model == 'account.payment':
        table, amount = 'account_payment', 'amount'
        where = "state NOT IN ('cancel', 'cancelled')"
    else:
        table, amount = 'account_move', 'amount_total'
        where = "state = 'posted' AND move_type = 'entry'"
    env.cr.execute(
        'SELECT company_id, partner_id, date, %(a)s AS amount, '
        'array_agg(id ORDER BY id) AS ids FROM %(t)s '
        'WHERE %(w)s AND partner_id IS NOT NULL '
        'GROUP BY company_id, partner_id, date, %(a)s '
        'HAVING count(*) > 1 ORDER BY count(*) DESC, date DESC LIMIT %(l)s'
        % {'a': amount, 't': table, 'w': where, 'l': int(limit)})
    return env.cr.dictfetchall()


def report_same_key(env, log_model):
    """A5: log the look-alike groups as a worklist for a human. Returns groups."""
    total = 0
    for model in ('account.payment', 'account.move'):
        groups = same_key_groups(env, model)
        total += len(groups)
        log_model.log(model=model, pgre_id=0, vps_id=0, action='conflict', dry_run=False,
                      summary='Same-key worklist %s: %d group(s) share company+partner+'
                              'amount+date; nothing cancelled, review by hand.'
                              % (model, len(groups)))
        for group in groups:
            log_model.log(model=model, pgre_id=0, vps_id=0, action='info', dry_run=False,
                          summary='Same-key group %s company=%s partner=%s date=%s '
                                  'amount=%s: vps ids %s.'
                                  % (model, group['company_id'], group['partner_id'],
                                     group['date'], group['amount'],
                                     ', '.join(str(i) for i in group['ids'])))
    return total


def _source_ids(remote, model):
    """Every source id still present, honouring the model's read options.

    crm.lead must be read with ``active_test`` off: an archived opportunity is
    still a source record, and its local mirror is expected to stay archived
    rather than be reported as deleted.
    """
    ids = set()
    for row in remote.search_read(model, specs.source_domain(model), ['id'],
                                  batch=1000,
                                  context=specs.source_context(model)):
        ids.add(row['id'])
    return ids


#: A source model can own bindings stored under a different local model:
#: product.template is reconciled onto property.details inventory records.
LOCAL_BINDING_MODELS = {
    'product.template': ('product.template', 'property.details'),
}


#: (model, amount field, source states that mean "live")
VERIFIED = (
    ('account.move', 'amount_total', ('posted',)),
    ('account.payment', 'amount', ('posted', 'in_process', 'paid')),
)
LOCAL_LIVE = ('posted', 'in_process', 'paid')
DRIFT_LOG_LIMIT = 200


def verify_bound(env, remote, model, amount_field, live):
    """Compare every bound record with its source: is one side live and the
    other not, do the amounts agree. The poller only reacts to source edits,
    so a local change or a missed update is otherwise silent. Read-only on
    both sides; each difference is logged, the count is returned."""
    log_model = env['pgre.sync.log']
    bindings = env['pgre.sync.binding'].search([
        ('model', '=', model), ('vps_id', '!=', False),
        ('state', '!=', 'deleted_source')])
    by_source = {b.pgre_id: b.vps_id for b in bindings}
    ids = sorted(by_source)
    source = {}
    for start in range(0, len(ids), 1000):
        for row in remote.search_read(model, [('id', 'in', ids[start:start + 1000])],
                                      ['state', amount_field], batch=1000):
            source[row['id']] = row
    local = {r.id: r for r in env[model].sudo().browse(list(by_source.values())).exists()}
    counts = {'checked': 0, 'gone': 0, 'state': 0, 'amount': 0}
    for pgre_id, vps_id in by_source.items():
        row, record = source.get(pgre_id), local.get(vps_id)
        if not row:
            continue  # gone at source: the key sweep above owns that case
        counts['checked'] += 1
        if not record:
            counts['gone'] += 1
            continue
        if model == 'account.move' and record.move_type in ('out_invoice', 'out_refund'):
            continue  # customer invoices are Odoo's own, not mirrored
        source_live, local_live = row.get('state') in live, record.state in LOCAL_LIVE
        problem = ''
        if source_live != local_live:
            counts['state'] += 1
            problem = 'source is %s, VPS copy is %s' % (row.get('state'), record.state)
        elif source_live and abs((row.get(amount_field) or 0.0) - (record[amount_field] or 0.0)) >= 0.01:
            counts['amount'] += 1
            problem = 'source amount %s, VPS amount %s' % (row.get(amount_field), record[amount_field])
        if problem and counts['state'] + counts['amount'] <= DRIFT_LOG_LIMIT:
            log_model.log(model=model, pgre_id=pgre_id, vps_id=vps_id, action='conflict',
                          dry_run=False, summary='Drift on %s %s: %s.'
                          % (model, record.display_name, problem))
    log_model.log(model=model, pgre_id=0, vps_id=0, action='info', dry_run=False,
                  summary='Verify %s: %d checked, %d state differs, %d amount differs, '
                          '%d link(s) to a deleted VPS record'
                          % (model, counts['checked'], counts['state'], counts['amount'],
                             counts['gone']))
    return counts['state'] + counts['amount']


def run_reconcile(env, remote=None):
    if remote is None:
        from .pgre_remote import PgreRemote
        remote = PgreRemote.from_env(env)

    binding_model = env['pgre.sync.binding']
    log_model = env['pgre.sync.log']
    totals = {'deleted': 0, 'flagged': 0, 'dropped': 0, 'bindings': 0}

    for model in specs.WATCHED:
        source_ids = set()
        try:
            source_ids = _source_ids(remote, model)
        except Exception as exc:
            _logger.exception('PGRE reconcile failed fetching ids for %s', model)
            log_model.log_error(
                model=model, pgre_id=0, vps_id=0, dry_run=False,
                summary='Reconcile failed fetching source ids for %s' % model,
                error=exc)
            continue

        bindings = binding_model.search([
            ('model', 'in', LOCAL_BINDING_MODELS.get(model, (model,))),
            ('state', 'not in', ('deleted_source',)),
        ])
        counts = {'deleted': 0, 'flagged': 0, 'dropped': 0}
        for binding in bindings:
            if binding.pgre_id in source_ids:
                continue
            if not binding.vps_id:
                counts['dropped'] += 1
                log_model.log(
                    model=model, pgre_id=binding.pgre_id, vps_id=0,
                    action='info', dry_run=False,
                    summary='Dropped never-applied binding (record gone at source).')
                binding.unlink()
                continue
            record = env[binding.model].browse(binding.vps_id)
            if not record.exists():
                counts['dropped'] += 1
                log_model.log(
                    model=model, pgre_id=binding.pgre_id, vps_id=binding.vps_id,
                    action='info', dry_run=False,
                    summary='Dropped binding: VPS record no longer exists.')
                binding.unlink()
                continue
            if binding.model == 'crm.lead':
                # Losing an opportunity is soft: the local lead keeps its
                # history and is archived, never unlinked.
                counts['flagged'] += 1
                if record.active:
                    record.write({'active': False})
                binding.state = 'deleted_source'
                log_model.log(
                    model=model, pgre_id=binding.pgre_id, vps_id=record.id,
                    action='conflict', dry_run=False,
                    summary='Source opportunity deleted; local lead archived and '
                            'binding flagged.')
                continue
            if binding.model == 'property.details':
                # Inventory is master data: never delete a local unit because
                # an upstream row disappeared.
                counts['flagged'] += 1
                binding.state = 'deleted_source'
                log_model.log(
                    model=model, pgre_id=binding.pgre_id, vps_id=record.id,
                    action='conflict', dry_run=False,
                    summary='Source unit deleted; local inventory kept and '
                            'binding flagged.')
                continue
            if record.state == 'draft':
                # Clean up per-line bindings before removing the mirror.
                if hasattr(env.get('account.move.line'), 'search') and model == 'account.move':
                    line_bindings = binding_model.search([
                        ('model', '=', 'account.move.line'),
                        ('vps_id', 'in', record.line_ids.ids)])
                    if line_bindings:
                        line_bindings.unlink()
                counts['deleted'] += 1
                log_model.log(
                    model=model, pgre_id=binding.pgre_id, vps_id=record.id,
                    action='delete', dry_run=False,
                    summary='Source record deleted; draft mirror removed.')
                binding.unlink()
                record.unlink()
            else:
                binding.state = 'deleted_source'
                counts['flagged'] += 1
                log_model.log(
                    model=model, pgre_id=binding.pgre_id, vps_id=record.id,
                    action='conflict', dry_run=False,
                    summary='Source record deleted but VPS copy is %s; kept and '
                            'flagged.' % record.state)
        totals['deleted'] += counts['deleted']
        totals['flagged'] += counts['flagged']
        totals['dropped'] += counts['dropped']
        totals['bindings'] += len(bindings)
        log_model.log(
            model=model, pgre_id=0, vps_id=0, action='info', dry_run=False,
            summary='Reconcile %s: %d binding(s) checked, deleted=%d flagged=%d '
                    'dropped=%d' % (model, len(bindings), counts['deleted'],
                                    counts['flagged'], counts['dropped']))

    for model, amount_field, live in VERIFIED:
        try:
            totals['drift'] = totals.get('drift', 0) + verify_bound(
                env, remote, model, amount_field, live)
        except Exception as exc:
            _logger.exception('PGRE verify failed for %s', model)
            log_model.log_error(model=model, pgre_id=0, vps_id=0, dry_run=False,
                                summary='Verify failed for %s' % model, error=exc)
    try:
        totals['same_key'] = report_same_key(env, log_model)
    except Exception as exc:
        _logger.exception('PGRE same-key sweep failed')
        log_model.log_error(model=None, pgre_id=0, vps_id=0, dry_run=False,
                            summary='Same-key sweep failed', error=exc)
    summary = ('bindings=%(bindings)d deleted=%(deleted)d flagged=%(flagged)d '
               'dropped=%(dropped)d' % totals) + ' drift=%d' % totals.get('drift', 0) \
        + ' same_key=%d' % totals.get('same_key', 0)
    _logger.info('PGRE reconcile: %s', summary)
    cursor_model = env['pgre.sync.cursor']
    for model in specs.WATCHED:
        cursor_model.get_cursor(model).write({'last_run': fields.Datetime.now()})
    return dict(totals, summary=summary)