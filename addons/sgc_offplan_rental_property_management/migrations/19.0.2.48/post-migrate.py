# -*- coding: utf-8 -*-
"""19.0.2.48 - M1 (stagger to :53) and M5 corrected.

19.0.2.47 aborted: `res_users_notification_type` is
``CHECK (notification_type = 'email' OR NOT share)`` - an **internal** user must
have ``email``, so the alert recipient cannot be switched to in-app by policy.
That is a platform constraint, not a preference. M5 is therefore contained the
only way that is honest and effective:

* clear the accrued backlog (cancel the ``exception`` rows) so nothing is retried;
* record email as OUT OF SCOPE pending provisioning, with the reason;
* rely on ``outgoing_failures`` (added 19.0.2.45, surfaced on every verdict and in
  the report) so any future accrual is **visible** rather than silent. We cannot
  stop an internal user's notification from being generated; we can guarantee that
  its failure is reported.

M1 re-applied: 19.0.2.47 rolled back, so the stagger had not landed.

Guarded, idempotent, self-logging. No chain row, hash or payload is touched.
"""

import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    # ---- M1: stagger -------------------------------------------------------
    cr.execute(
        """
        UPDATE ir_cron c
           SET nextcall = date_trunc('hour', now()) + interval '1 day 53 minutes'
          FROM ir_act_server s
          JOIN ir_model m ON m.id = s.model_id
         WHERE s.id = c.ir_actions_server_id
           AND m.model = 'rent.contract'
        """,
    )
    _logger.info('19.0.2.48: M1 expiry cron staggered to :53 = %s row(s)', cr.rowcount)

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
        _logger.info('19.0.2.48: M1 cron id=%s nextcall=%s', row[0], row[1])

    cr.execute(
        "SELECT count(*), coalesce(max(duration_ms), 0) FROM sgc_audit_verdict "
        "WHERE duration_ms IS NOT NULL",
    )
    n, worst = cr.fetchone()
    _logger.info(
        '19.0.2.48: M1 verification duration_ms over %s run(s): worst=%s ms; the '
        '31-minute stagger margin must stay above the p95 as Wave 2 grows the chain',
        n, worst,
    )

    # ---- M5: clear the backlog; record why preference cannot be changed ----
    cr.execute(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE conrelid = 'res_users'::regclass AND conname = 'res_users_notification_type'",
    )
    row = cr.fetchone()
    _logger.info(
        '19.0.2.48: M5 internal users must keep notification_type=email by CHECK '
        'constraint (%s); the recipient preference cannot be switched in-app',
        (row or ['<missing>'])[0],
    )

    cr.execute("UPDATE mail_mail SET state = 'cancel' WHERE state = 'exception'")
    _logger.info('19.0.2.48: M5 outgoing exception rows cancelled = %s', cr.rowcount)

    cr.execute("SELECT count(*) FROM mail_mail WHERE state = 'exception'")
    _logger.info('19.0.2.48: M5 remaining outgoing exceptions = %s (expected 0)',
                 cr.fetchone()[0])
    cr.execute("SELECT count(*) FROM ir_mail_server")
    _logger.info('19.0.2.48: M5 mail servers = %s. EMAIL IS OUT OF SCOPE pending '
                 'provisioning; accrual is surfaced as outgoing_failures on every '
                 'verdict and in the report, so it cannot fail silently again.',
                 cr.fetchone()[0])

    cr.execute("SELECT count(*) FROM sgc_critical_audit_event")
    _logger.info('19.0.2.48: chain events = %s (unchanged)', cr.fetchone()[0])
