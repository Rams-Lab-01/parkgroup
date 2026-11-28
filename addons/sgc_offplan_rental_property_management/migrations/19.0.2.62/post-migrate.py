# 19.0.2.62 post-migrate.
# Entry 52 verification: batch 3 is only live if the five newly gated
# models carry their bound 'Delete with audit reason' action (32 total).
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)
EXPECTED_ACTIONS = 32


def migrate(cr, version):
    # XML data updates are still cached in the ORM when post-migrate runs
    # (created records flush on xmlid assignment, updates do not); flush so
    # the raw SQL below sees the final rows.
    api.Environment(cr, SUPERUSER_ID, {}).flush_all()
    cr.execute("""
        SELECT count(*) FROM ir_act_window a
          JOIN ir_model_data d ON d.res_id = a.id AND d.model = 'ir.actions.act_window'
         WHERE d.module = 'sgc_offplan_rental_property_management'
           AND d.name LIKE 'critical_audit_delete_with_reason_%'
    """)
    total = cr.fetchone()[0]
    cr.execute("""
        SELECT count(*) FROM ir_act_window a
          JOIN ir_model_data d ON d.res_id = a.id AND d.model = 'ir.actions.act_window'
         WHERE d.module = 'sgc_offplan_rental_property_management'
           AND d.name LIKE 'critical_audit_delete_with_reason_%'
           AND a.binding_model_id IS NOT NULL
           AND a.binding_view_types LIKE '%%form%%'
    """)
    bound = cr.fetchone()[0]
    _logger.info('19.0.2.62: delete-with-reason actions = %s (expected %s), '
                 'bound with a form view type = %s', total, EXPECTED_ACTIONS, bound)
    if total != EXPECTED_ACTIONS or bound != EXPECTED_ACTIONS:
        _logger.error('19.0.2.62: delete-with-reason bindings incomplete '
                      '(total=%s, bound=%s, expected=%s)',
                      total, bound, EXPECTED_ACTIONS)
    cr.execute("""
        SELECT count(*) FROM ir_act_window a
          JOIN ir_model_data d ON d.res_id = a.id AND d.model = 'ir.actions.act_window'
         WHERE d.module = 'sgc_offplan_rental_property_management'
           AND d.name LIKE 'critical_audit_delete_with_reason_%'
           AND coalesce(a.context, '') LIKE '%%len(%%'
    """)
    unsafe = cr.fetchone()[0]
    _logger.info('19.0.2.62: delete-with-reason actions with client-unsafe '
                 '(len) context = %s (expected 0)', unsafe)
    if unsafe:
        _logger.error('19.0.2.62: %s action(s) still carry len() in their '
                      'context; the web client cannot open them', unsafe)
