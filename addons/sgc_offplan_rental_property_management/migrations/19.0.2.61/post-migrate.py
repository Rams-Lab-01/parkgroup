# 19.0.2.61 post-migrate.
# Entry 51 verification: batch 2 is only live if the six new gated models
# actually carry their bound "Delete with audit reason" action (27 total).
# Counts the module's critical_audit_delete_with_reason_* records and asserts
# each is bound with a form view type; logs the result.
import logging

_logger = logging.getLogger(__name__)
EXPECTED_ACTIONS = 27


def migrate(cr, version):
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
    _logger.info('19.0.2.61: delete-with-reason actions = %s (expected %s), '
                 'bound with a form view type = %s', total, EXPECTED_ACTIONS, bound)
    if total != EXPECTED_ACTIONS or bound != EXPECTED_ACTIONS:
        _logger.error('19.0.2.61: delete-with-reason bindings incomplete '
                      '(total=%s, bound=%s, expected=%s)',
                      total, bound, EXPECTED_ACTIONS)
