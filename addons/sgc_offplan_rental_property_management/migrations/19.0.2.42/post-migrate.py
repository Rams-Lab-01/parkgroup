# -*- coding: utf-8 -*-
"""19.0.2.42 - the verification verdict log gains mail.thread.

Why this exists: ``mail.activity.create()`` calls ``message_notify()`` on the
linked record's model. The verdict model was a plain ``models.Model``, so alert
delivery raised ``AttributeError: 'sgc.critical.audit.verdict' object has no
attribute 'message_notify'`` (caught by the T2 negative test). The verdict row
still persisted because delivery runs on its own transaction, but no alert could
be delivered. Mixing in ``mail.thread`` and ``mail.activity.mixin`` makes the
verdict a first-class carrier of activities.

Guarded, idempotent, self-logging. No chain row is touched; no verdict row is
modified or deleted.
"""

import logging

_logger = logging.getLogger(__name__)

VERDICT_MODEL = 'sgc.critical.audit.verdict'


def migrate(cr, version):
    cr.execute(
        "select count(*) from ir_model_fields f join ir_model m on m.id = f.model_id "
        "where m.model = %s and f.name in ('message_ids', 'activity_ids')",
        (VERDICT_MODEL,),
    )
    logged = cr.fetchone()[0]
    _logger.info(
        '19.0.2.42: verdict model mail.thread/activity fields present = %s (expected 2)',
        logged,
    )
    if logged != 2:
        _logger.error(
            '19.0.2.42: expected 2 mail mixin fields on %s, found %s. Alert delivery '
            'may still fail.', VERDICT_MODEL, logged,
        )

    cr.execute(
        "select count(*) from ir_model_access a join ir_model m on m.id = a.model_id "
        "where m.model = %s", (VERDICT_MODEL,),
    )
    _logger.info('19.0.2.42: verdict ACL rows = %s', cr.fetchone()[0])

    cr.execute('select count(*) from sgc_audit_verdict')
    _logger.info('19.0.2.42: existing verdict rows = %s (unchanged)', cr.fetchone()[0])
