"""PGRE Sync units: fill unit and project on records mirrored before the sync read the legacy unit.

Fill-only: a unit already on the local record (derived from the invoice it
settled) is never replaced; the legacy unit is stored beside it in
pgre_property_id and a difference is logged as a conflict for review.
"""

import logging

from .applier import PgreApplier
from .specs import get_config

_logger = logging.getLogger(__name__)

MODELS = ('account.payment', 'account.move')

#: Local ids deliberately removed from a unit by a data repair. The fill-only
#: backfill must never put them back; configure comma/space separated ids in
#: ``pgre_sync.backfill_exclude_vps_ids``.
EXCLUDE_PARAM = 'pgre_sync.backfill_exclude_vps_ids'


def _excluded_vps_ids(env):
    raw = get_config(env, EXCLUDE_PARAM, '') or ''
    ids = set()
    for token in raw.replace(',', ' ').split():
        try:
            ids.add(int(token))
        except ValueError:
            continue
    return ids


def backfill_units(env, remote=None, dry_run=True):
    if remote is None:
        from .pgre_remote import PgreRemote
        remote = PgreRemote.from_env(env)
        remote.authenticate()
    applier = PgreApplier(env, remote, dry_run=dry_run)
    binding_model = env['pgre.sync.binding']
    excluded = _excluded_vps_ids(env)
    totals = {}
    for model in MODELS:
        counts = totals[model] = {'checked': 0, 'filled': 0, 'same': 0, 'differs': 0,
                                  'unmapped': 0, 'excluded': 0}
        rows = remote.search_read(model, [['property_id', '!=', False]], ['property_id'], batch=1000)
        unit_of = {row['id']: row['property_id'] for row in rows}
        for binding in binding_model.search([('model', '=', model), ('pgre_id', 'in', list(unit_of))]):
            record = env[model].browse(binding.vps_id)
            if not record.exists():
                continue
            if record.id in excluded:
                counts['excluded'] += 1
                continue
            counts['checked'] += 1
            unit = applier.resolve_unit(unit_of[binding.pgre_id])
            if not unit:
                counts['unmapped'] += 1
                continue
            vals = {}
            if record.pgre_property_id != unit:
                vals['pgre_property_id'] = unit.id
            label = '%s %s (pgre #%s)' % (model, record.display_name or record.id, binding.pgre_id)
            if not record.property_id:
                counts['filled'] += 1
                vals.update(property_id=unit.id, project_id=unit.project_id.id)
                applier._log('write', '%s: unit %s, %s.' % (label, unit.unit_number, unit.project_id.name),
                             model=model, pgre_id=binding.pgre_id, vps_id=record.id)
            elif record.property_id == unit:
                counts['same'] += 1
            else:
                counts['differs'] += 1
                applier._log('conflict', '%s: local unit %s (%s), legacy unit %s (%s); local kept.' % (
                    label, record.property_id.unit_number, record.project_id.name,
                    unit.unit_number, unit.project_id.name),
                    model=model, pgre_id=binding.pgre_id, vps_id=record.id)
            if vals and not dry_run:
                record.write(vals)
    summary = '; '.join('%s: %s' % (model, ' '.join('%s=%s' % kv for kv in c.items()))
                        for model, c in totals.items())
    _logger.info('PGRE unit backfill (dry_run=%s): %s', dry_run, summary)
    return {'dry_run': dry_run, 'summary': summary, 'models': totals}
