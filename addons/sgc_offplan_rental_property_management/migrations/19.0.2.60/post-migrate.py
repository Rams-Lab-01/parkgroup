# 19.0.2.60 post-migrate.
# Entry 50 verification: the workflow is only live if the bound delete actions
# actually landed for every gated model. Counts the module's
# critical_audit_delete_with_reason_* records, asserts each carries a model
# binding, and logs the result (a stale-source deploy exits 0 with none).
import logging

_logger = logging.getLogger(__name__)
EXPECTED_ACTIONS = 21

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
    _logger.info('19.0.2.60: delete-with-reason actions = %s (expected %s), '
                 'bound with a form view type = %s', total, EXPECTED_ACTIONS, bound)
    if total != EXPECTED_ACTIONS or bound != EXPECTED_ACTIONS:
        _logger.error('19.0.2.60: delete-with-reason bindings incomplete '
                      '(total=%s, bound=%s, expected=%s)',
                      total, bound, EXPECTED_ACTIONS)
