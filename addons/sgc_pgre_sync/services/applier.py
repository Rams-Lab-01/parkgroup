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
from .applier_crm import CrmMixin
from .applier_move import MoveMixin
from .applier_payment import PaymentMixin
from .applier_reconcile import ReconcileMixin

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


class PgreApplier(PgreApplierBase, MoveMixin, PaymentMixin, ReconcileMixin, CrmMixin):
    """Composite applier combining move, payment, CRM and inventory logic."""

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
                    counts[outcome] = counts.get(outcome, 0) + 1
                    break
                except DependencyMissing as exc:
                    # An unmapped reference (journal, account, ...) is a DATA
                    # gap, not a code defect: park the record so the poll
                    # finishes cleanly and the admin gets one actionable list.
                    counts['parked'] += 1
                    binding = self.binding_model.get_binding(model, pgre_id)
                    if binding and not self.dry_run:
                        binding.write({'state': 'needs_review',
                                       'last_error': str(exc)[:2000]})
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
                    binding = self.binding_model.get_binding(model, pgre_id)
                    if binding and not self.dry_run:
                        binding.write({'state': 'needs_review',
                                       'last_error': str(exc)[:2000]})
                    self._log_error('Failed to apply %s #%s' % (model, pgre_id), exc,
                                    model=model, pgre_id=pgre_id,
                                    vps_id=binding.vps_id if binding else 0)
                    break
        return counts

    def _apply_one(self, model, record):
        pgre_id = record.get('id')
        write_date = record.get('write_date')
        binding = self.binding_model.get_binding(model, pgre_id)
        source_state = record.get('state') or 'draft'

        if not binding and source_state in ('cancel', 'canceled', 'cancelled'):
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
        if model == 'crm.lead':
            return self.apply_lead(record, binding)
        if model == 'product.template':
            return self.apply_unit(record, binding)
        raise ValueError('Unsupported sync model %s' % model)
