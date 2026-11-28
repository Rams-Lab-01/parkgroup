"""PGRE Sync poller: pull source deltas and hand them to the applier."""

import datetime
import logging

from odoo import fields

from . import specs
from .applier import PgreApplier

_logger = logging.getLogger(__name__)

# Reprocess this window before the cursor to tolerate clock drift and
# out-of-order writes; the applier's idempotency check makes it a no-op.
OVERLAP_MINUTES = 5


def run_poll(env, remote=None, dry_run_override=None, capture=None):
    """One poll cycle across all watched models.

    ``remote`` may be injected (tests); otherwise it is built from config
    parameters and the caller is responsible for having authenticated it.
    ``capture`` buffers log rows in memory instead of writing them (post-test).
    Returns a summary dict.
    """
    if remote is None:
        from .pgre_remote import PgreRemote
        remote = PgreRemote.from_env(env)

    dry_run = specs.get_dry_run(env)
    if dry_run_override is not None:
        dry_run = bool(dry_run_override)

    totals = {}
    for model in specs.WATCHED:
        counts = _poll_model(env, remote, model, dry_run, capture)
        totals[model] = counts
        if counts.get('errors'):
            _alert_errors(env, model, counts)

    summary = ' | '.join(
        '%s: %s' % (model, _fmt_counts(counts))
        for model, counts in totals.items())
    result = {'dry_run': dry_run, 'summary': summary, 'models': totals}
    _logger.info('PGRE poll: %s', summary)
    return result


def _poll_model(env, remote, model, dry_run, capture=None):
    cursor_model = env['pgre.sync.cursor']
    cursor = cursor_model.get_cursor(model)
    start = cursor.last_write_date or specs.get_start_write_date(env)
    lower = _minus_minutes(start, OVERLAP_MINUTES)

    applier = PgreApplier(env, remote, dry_run=dry_run, capture=capture)
    counts = {'processed': 0, 'created': 0, 'updated': 0, 'skipped': 0,
              'errors': 0, 'deleted': 0, 'parked': 0}

    try:
        rows = list(remote.search_read(
            model, [('write_date', '>', lower)], specs.source_fields(model),
            order='write_date asc, id asc'))
    except Exception as exc:
        _logger.exception('PGRE poll failed fetching %s', model)
        env['pgre.sync.log'].log_error(
            model=model, pgre_id=0, vps_id=0, dry_run=dry_run,
            summary='Poll failed fetching %s: %s' % (model, exc), error=exc)
        return {'processed': 0, 'created': 0, 'updated': 0, 'skipped': 0,
                'errors': 1, 'deleted': 0, 'parked': 0}

    for record in rows:
        # Rollback isolation is handled per record inside apply_records.
        batch = applier.apply_records(model, [record])
        _tally(counts, batch)
        # Per-record cursor advance: only move forward for successfully
        # processed records, so one bad record does not rewind the whole cycle.
        wd = record.get('write_date')
        if wd:
            cursor.write({
                'last_write_date': str(wd)[:19].replace('T', ' '),
                'last_run': fields.Datetime.now(),
                'last_result': _fmt_counts(counts),
            })
        # progressive commit every N records (cron only)
        if counts['processed'] % COMMIT_EVERY == 0 and env.context.get('cron_id'):
            env.cr.commit()

    # A record that failed is queued as a needs_review binding carrying its
    # error, and the cursor has moved past it: retry the queue, oldest attempt
    # first and at most daily each, so a fixed mapping heals it unattended.
    # ponytail: fixed daily retry; back off per record if the queue grows large.
    queued = env['pgre.sync.binding'].search([
        ('model', '=', model), ('state', '=', 'needs_review'), ('last_error', '!=', False),
        ('pgre_id', 'not in', [r['id'] for r in rows]),
        ('write_date', '<', fields.Datetime.subtract(fields.Datetime.now(), hours=RETRY_AFTER_HOURS)),
    ], order='write_date, id', limit=RETRY_LIMIT)
    if queued:
        for record in remote.read(model, queued.mapped('pgre_id'), specs.source_fields(model)):
            _tally(counts, applier.apply_records(model, [record]))
        counts['retried'] = len(queued)

    return counts


def _tally(counts, batch):
    for key, value in batch.items():
        counts[key] = counts.get(key, 0) + value


def _fmt_counts(counts):
    return ('N=%(processed)d C=%(created)d U=%(updated)d S=%(skipped)d '
            'D=%(deleted)d P=%(parked)d E=%(errors)d') % counts


def _minus_minutes(dt_string, minutes):
    value = fields.Datetime.from_string(dt_string)
    value -= datetime.timedelta(minutes=minutes)
    return fields.Datetime.to_string(value)


COMMIT_EVERY = 25
#: Queued failures retried per model per poll, and how long each waits.
RETRY_LIMIT = 200
RETRY_AFTER_HOURS = 24


def _alert_errors(env, model, counts):
    email = specs.get_alert_email(env)
    if not email:
        return
    env['mail.mail'].sudo().create({
        'subject': 'PGRE Sync: %s error(s) polling %s' % (counts['errors'], model),
        'body_html': '<p>PGRE poll hit %s error(s) on %s. Check pgre.sync.log '
                     'action=error.</p>' % (counts['errors'], model),
        'email_to': email,
    }).send(raise_exception=False)