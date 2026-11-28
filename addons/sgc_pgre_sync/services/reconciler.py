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
            for row in remote.search_read(model, [], ['id'], batch=1000):
                source_ids.add(row['id'])
        except Exception as exc:
            _logger.exception('PGRE reconcile failed fetching ids for %s', model)
            log_model.log_error(
                model=model, pgre_id=0, vps_id=0, dry_run=False,
                summary='Reconcile failed fetching source ids for %s' % model,
                error=exc)
            continue

        bindings = binding_model.search([
            ('model', '=', model),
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
            record = env[model].browse(binding.vps_id)
            if not record.exists():
                counts['dropped'] += 1
                log_model.log(
                    model=model, pgre_id=binding.pgre_id, vps_id=binding.vps_id,
                    action='info', dry_run=False,
                    summary='Dropped binding: VPS record no longer exists.')
                binding.unlink()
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

    summary = ('bindings=%(bindings)d deleted=%(deleted)d flagged=%(flagged)d '
               'dropped=%(dropped)d' % totals)
    _logger.info('PGRE reconcile: %s', summary)
    cursor_model = env['pgre.sync.cursor']
    for model in specs.WATCHED:
        cursor_model.get_cursor(model).write({'last_run': fields.Datetime.now()})
    return dict(totals, summary=summary)