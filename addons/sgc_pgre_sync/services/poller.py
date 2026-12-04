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
    start = cursor.last_write_date or specs.get_start_write_date(env, model)
    lower = _minus_minutes(start, OVERLAP_MINUTES)

    applier = PgreApplier(env, remote, dry_run=dry_run, capture=capture)
    counts = {'processed': 0, 'created': 0, 'updated': 0, 'skipped': 0,
              'errors': 0, 'deleted': 0, 'parked': 0}

    try:
        domain = [('write_date', '>', lower)] + specs.source_domain(model) + specs.poll_domain(model)
        rows = list(remote.search_read(
            model, domain, specs.source_fields(model),
            order=specs.source_order(model),
            context=specs.source_context(model)))
    except Exception as exc:
        _logger.exception('PGRE poll failed fetching %s', model)
        env['pgre.sync.log'].log_error(
            model=model, pgre_id=0, vps_id=0, dry_run=dry_run,
            summary='Poll failed fetching %s: %s' % (model, exc), error=exc)
        return {'processed': 0, 'created': 0, 'updated': 0, 'skipped': 0,
                'errors': 1, 'deleted': 0, 'parked': 0}

    # Records whose latest apply failed are never refetched by the write_date
    # cursor (it moves past them), so 112 PGRE moves stayed missing from
    # 14-22 Oct 2026 until replayed by hand. Retry them every poll; the cursor
    # guard below never moves backwards for these older write_dates.
    seen = {r.get('id') for r in rows}
    retry_ids = [i for i in _failed_ids(env, model) if i not in seen]
    if retry_ids:
        try:
            rows += list(remote.search_read(
                model, [('id', 'in', retry_ids)] + specs.source_domain(model) + specs.poll_domain(model),
                specs.source_fields(model), order=specs.source_order(model),
                context=specs.source_context(model)))
        except Exception:
            _logger.exception('PGRE poll failed refetching %s failed records', model)

    # Records the owner wants looked at by a person first: system parameter
    # pgre_sync.hold.<model> = comma-separated source ids. Logged as parked so
    # they come back on their own once taken off the list.
    held = {int(i) for i in (env['ir.config_parameter'].sudo().get_param(
        'pgre_sync.hold.%s' % model) or '').replace(' ', '').split(',') if i.isdigit()}
    for record in [r for r in rows if r.get('id') in held]:
        env['pgre.sync.log'].log(
            model=model, pgre_id=record['id'], vps_id=0, action='conflict', dry_run=dry_run,
            summary='Parked %s #%s: on the hold list (pgre_sync.hold.%s), not applied.'
                    % (model, record['id'], model))
    rows = [r for r in rows if r.get('id') not in held]

    for record in rows:
        # Rollback isolation is handled per record inside apply_records.
        batch = applier.apply_records(model, [record])
        _tally(counts, batch)
        # Per-record cursor advance: only move forward for successfully
        # processed records, so one bad record does not rewind the whole cycle.
        # CRM is read active-first (so the live opportunity wins the local
        # match), which means write_dates are not monotonic; never let such a
        # read order move the cursor backwards.
        wd = record.get('write_date')
        if wd and not dry_run:
            wd_str = str(wd)[:19].replace('T', ' ')
            cursor_vals = {
                'last_run': fields.Datetime.now(),
                'last_result': _fmt_counts(counts),
            }
            current = (fields.Datetime.to_string(cursor.last_write_date)
                       if cursor.last_write_date else '')
            if not current or wd_str > current:
                cursor_vals['last_write_date'] = wd_str
            cursor.write(cursor_vals)
        # progressive commit every N records (cron only)
        if counts['processed'] % COMMIT_EVERY == 0 and env.context.get('cron_id'):
            env.cr.commit()

    return counts


#: Own cursor for the posted-correction watch (pgre.sync.cursor is keyed by name).
POSTED_WATCH = 'posted_watch'
POSTED_FIELDS = ['name', 'move_type', 'state', 'company_id', 'partner_id', 'ref',
                 'amount_total', 'line_ids', 'write_date']


def run_posted_watch(env, remote, dry_run=True, ids=None, since=None):
    """Copy PGRE's corrections on posted entries onto their local copies.

    Runs apart from the main poll and only ever changes a line's account (see
    ``MoveMixin.correct_posted``), so it may run while the main poll is paused.
    Covers customer invoices too: they are never created from PGRE, but a
    correction PGRE makes to one is copied onto Odoo's own invoice.
    Only lines PGRE wrote after ``since`` (default: the cursor) are compared.
    ``ids`` limits the run to these PGRE moves; the cursor is left alone then.
    """
    cursor = env['pgre.sync.cursor'].get_cursor(POSTED_WATCH)
    start = since or (fields.Datetime.to_string(cursor.last_write_date) if cursor.last_write_date
                      else specs.get_start_write_date(env))
    lower = _minus_minutes(start, OVERLAP_MINUTES)
    domain = [('id', 'in', list(ids))] if ids else [('write_date', '>', lower)]
    rows = remote.search_read('account.move', domain + [('state', '=', 'posted')], POSTED_FIELDS,
                              order='write_date asc, id asc')
    applier = PgreApplier(env, remote, dry_run=dry_run)
    counts = {'processed': 0, 'updated': 0, 'skipped': 0, 'parked': 0, 'errors': 0}
    for record in rows:
        counts['processed'] += 1
        try:
            with env.cr.savepoint():
                counts[applier.correct_posted(record, since=lower)] += 1
        except Exception as exc:  # DependencyMissing included: logged, the watch goes on
            counts['errors'] += 1
            applier._log_error('Posted correction failed for account.move #%s' % record.get('id'), exc,
                               model='account.move', pgre_id=record.get('id'))
        if not dry_run and not ids:
            cursor.write({'last_write_date': str(record['write_date'])[:19].replace('T', ' '),
                          'last_run': fields.Datetime.now(),
                          'last_result': ' '.join('%s=%s' % kv for kv in counts.items())})
        if counts['processed'] % COMMIT_EVERY == 0 and env.context.get('cron_id'):
            env.cr.commit()
    return counts


def _failed_ids(env, model, limit=None):
    """Source ids never created locally whose most recent (non dry-run) log line is an error."""
    env.cr.execute("""
        SELECT pgre_id FROM (
            SELECT DISTINCT ON (pgre_id) pgre_id, action, summary, create_date FROM pgre_sync_log
            WHERE model = %s AND pgre_id > 0 AND NOT coalesce(dry_run, false)
            ORDER BY pgre_id, id DESC) last
        WHERE (action = 'error'
               -- parked for a missing dependency: the cursor has moved past it,
               -- so nothing else would ever bring it back
               OR (action = 'conflict' AND summary LIKE 'Parked %%'
                   AND create_date < now() - interval '6 hours'))
          -- only records never created locally; a failing update of a bound
          -- record stays in needs_review instead of erroring every poll
          AND NOT EXISTS (SELECT 1 FROM pgre_sync_binding b
                          WHERE b.model = %s AND b.pgre_id = last.pgre_id) ORDER BY pgre_id LIMIT %s""", (model, model, limit or RETRY_LIMIT))
    return [r[0] for r in env.cr.fetchall()]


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
RETRY_LIMIT = 200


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