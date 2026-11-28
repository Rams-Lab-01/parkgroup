"""PGRE Sync applier: composite class.
Split into base, move, and payment mixins for maintainability.
"""

import traceback

import logging
import time

from odoo import fields

from . import specs
from .applier_base import (
    DependencyMissing,
    PgreApplierBase,
    source_write_date_str,
)
from .applier_move import MoveMixin
from .applier_payment import CANCELLED_SOURCE_STATES, PaymentMixin

_logger = logging.getLogger(__name__)

__all__ = ['PgreApplier']


#: Transient PostgreSQL conflicts worth retrying rather than reporting as a
#: data error. The engine can collide with Odoo's own crons (auto-vacuum,
#: draft posting, ...), which is contention, not a mapping problem.
RETRYABLE_MARKERS = (
    'could not serialize access',
    'deadlock detected',
    'could not obtain lock',
)


def _is_retryable(exc):
    text = '%s %s' % (type(exc).__name__, exc)
    return any(marker in text for marker in RETRYABLE_MARKERS)


class PgreApplier(PgreApplierBase, MoveMixin, PaymentMixin):
    """Composite applier combining move and payment logic."""

    def apply_records(self, model, records):
        """Apply each record inside its OWN savepoint.

        The savepoint must sit OUTSIDE the try/except: if the handler caught
        the exception inside the block, the savepoint would commit and a
        half-built record would survive a failed apply. Letting it propagate
        first discards only that record's partial writes.
        """
        counts = {'processed': 0, 'created': 0, 'updated': 0, 'skipped': 0,
                  'errors': 0, 'deleted': 0, 'parked': 0}
        for record in records:
            counts['processed'] += 1
            pgre_id = record.get('id')
            for attempt in range(2):
                try:
                    with self.env.cr.savepoint():
                        outcome = self._apply_one(model, record)
                        if outcome == 'skipped':
                            self._drop_queued(model, pgre_id)
                    counts[outcome] = counts.get(outcome, 0) + 1
                    break
                except DependencyMissing as exc:
                    # An unmapped reference (journal, account, ...) is a DATA
                    # gap, not a code defect: park the record so the poll
                    # finishes cleanly and the admin gets one actionable list.
                    counts['parked'] += 1
                    binding = self._mark_failed(model, record, exc)
                    self._log('conflict',
                              'Parked %s #%s: %s' % (model, pgre_id, exc),
                              model=model, pgre_id=pgre_id,
                              vps_id=binding.vps_id if binding else 0)
                    break
                except Exception as exc:
                    if attempt == 0 and _is_retryable(exc):
                        # Contention, not a bad record: back off and retry once.
                        _logger.info('Retrying %s #%s after transient conflict: %s',
                                     model, pgre_id, exc)
                        time.sleep(1.5)
                        continue
                    counts['errors'] += 1
                    binding = self._mark_failed(model, record, exc)
                    self._log_error('Failed to apply %s #%s' % (model, pgre_id), exc,
                                    model=model, pgre_id=pgre_id,
                                    vps_id=binding.vps_id if binding else 0)
                    break
        return counts

    def _mark_failed(self, model, record, exc):
        """Flag the record's binding needs_review with the reason.

        A record that never synced has no binding, and the poller's cursor
        moves past it, so it would be lost until the source changes again. It
        gets a binding without a VPS id instead: the queue the poller retries.
        """
        binding = self.binding_model.get_binding(model, record.get('id'))
        if self.dry_run:
            return binding
        vals = {'state': 'needs_review', 'last_error': str(exc)[:2000]}
        if binding:
            binding.write(vals)
        else:
            binding = self.binding_model.create(dict(
                vals, model=model, pgre_id=record.get('id'), vps_id=False,
                source_write_date=source_write_date_str(record)))
        return binding

    def _drop_queued(self, model, pgre_id):
        """A queued record found covered or cancelled leaves the retry queue."""
        binding = self.binding_model.get_binding(model, pgre_id)
        if binding and not binding.vps_id and binding.state == 'needs_review' and not self.dry_run:
            binding.unlink()

    def _apply_one(self, model, record):
        pgre_id = record.get('id')
        write_date = record.get('write_date')
        binding = self.binding_model.get_binding(model, pgre_id)
        source_state = record.get('state') or 'draft'

        # pgre payments say 'canceled'; matching 'cancel' alone created them as drafts
        if (not binding or not binding.vps_id) and source_state in CANCELLED_SOURCE_STATES:
            self._log('skip', 'Source %s #%s is cancelled; nothing to create.'
                      % (model, pgre_id), model=model, pgre_id=pgre_id)
            return 'skipped'

        if binding and binding.source_write_date and write_date:
            from .applier_base import as_dt
            bound_dt = as_dt(binding.source_write_date)
            src_dt = as_dt(write_date)
            if bound_dt and src_dt and bound_dt >= src_dt and binding.state in ('synced', 'conflict'):
                self._log('skip', 'Binding up to date (source write_date %s).'
                          % write_date, model=model, pgre_id=pgre_id,
                          vps_id=binding.vps_id)
                return 'skipped'

        if model == 'account.move':
            return self.apply_move(record, binding)
        if model == 'account.payment':
            return self.apply_payment(record, binding)
        raise ValueError('Unsupported sync model %s' % model)
