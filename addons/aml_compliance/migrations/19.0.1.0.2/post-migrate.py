# -*- coding: utf-8 -*-
"""Create the pg_trgm extension used by fuzzy sanctions screening."""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    try:
        with cr.savepoint():
            cr.execute('CREATE EXTENSION IF NOT EXISTS pg_trgm')
        _logger.info('AML: pg_trgm extension is present (migration).')
    except Exception:
        _logger.warning('AML: could not create pg_trgm automatically.', exc_info=True)
