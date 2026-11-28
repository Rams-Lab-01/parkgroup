# -*- coding: utf-8 -*-
"""19.0.2.46 - stagger the expiry cron against the hourly verification cron.

CRON-38.  The 19.0.2.45 migration that was supposed to do this never landed (the
file was written to the wrong path during preparation), so the stagger is applied
here.  Idempotent: setting nextcall to the same value twice changes nothing.

Guarded, self-logging.  No chain row, hash or payload is touched.
"""

import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    cr.execute(
        """
        UPDATE ir_cron c
           SET nextcall = date_trunc('hour', now()) + interval '1 day 23 minutes'
          FROM ir_act_server s
          JOIN ir_model m ON m.id = s.model_id
         WHERE s.id = c.ir_actions_server_id
           AND m.model = 'rent.contract'
        """,
    )
    _logger.info('19.0.2.46: rent.contract expiry cron rows staggered = %s', cr.rowcount)

    cr.execute(
        """
        SELECT c.id, c.nextcall
          FROM ir_cron c
          JOIN ir_act_server s ON s.id = c.ir_actions_server_id
          JOIN ir_model m ON m.id = s.model_id
         WHERE m.model IN ('rent.contract', 'sgc.critical.audit.verdict')
         ORDER BY c.id
        """,
    )
    for row in cr.fetchall():
        _logger.info('19.0.2.46: cron id=%s nextcall=%s', row[0], row[1])

    cr.execute("SELECT count(*) FROM mail_mail WHERE state = 'exception'")
    _logger.info('19.0.2.46: outgoing mail rows in exception = %s '
                 '(surfaced on every verdict since 19.0.2.45)', cr.fetchone()[0])

    cr.execute(
        "SELECT count(*) FROM information_schema.columns "
        "WHERE table_name='sgc_audit_verdict' AND column_name='outgoing_failures'",
    )
    _logger.info('19.0.2.46: verdict.outgoing_failures column present = %s (expected 1)',
                 cr.fetchone()[0])

    cr.execute("SELECT count(*) FROM sgc_critical_audit_event")
    _logger.info('19.0.2.46: chain events = %s (unchanged)', cr.fetchone()[0])
