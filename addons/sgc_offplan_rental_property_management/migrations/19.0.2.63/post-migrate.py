# 19.0.2.63 post-migrate.
# Entry 53 verification: the two new models inherit the audit mixin in the
# loaded registry, the 32 bound actions survive, and no action context is
# client-unsafe (Entry 52's py.js defect stays closed).
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)
EXPECTED_ACTIONS = 32


def migrate(cr, version):
    # XML data updates are still ORM-cached here; flush so the raw SQL below
    # sees the final rows.
    env = api.Environment(cr, SUPERUSER_ID, {})
    env.flush_all()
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
    cr.execute("""
        SELECT count(*) FROM ir_act_window a
          JOIN ir_model_data d ON d.res_id = a.id AND d.model = 'ir.actions.act_window'
         WHERE d.module = 'sgc_offplan_rental_property_management'
           AND d.name LIKE 'critical_audit_delete_with_reason_%'
           AND coalesce(a.context, '') LIKE '%%len(%%'
    """)
    unsafe = cr.fetchone()[0]
    wired = {}
    for model in ('crm.lead', 'property.portal.line'):
        mro = [getattr(cls, '_name', None) for cls in env.registry[model].__mro__]
        wired[model] = 'sgc.critical.audit.mixin' in mro
    _logger.info('19.0.2.63: delete-with-reason actions = %s (expected %s), '
                 'bound with a form view type = %s, client-unsafe (len) '
                 'context = %s (expected 0)', total, EXPECTED_ACTIONS, bound,
                 unsafe)
    _logger.info('19.0.2.63: batch-4 registry wiring %s', wired)
    if total != EXPECTED_ACTIONS or bound != EXPECTED_ACTIONS:
        _logger.error('19.0.2.63: delete-with-reason bindings unexpected '
                      '(total=%s, bound=%s, expected=%s)',
                      total, bound, EXPECTED_ACTIONS)
    if unsafe:
        _logger.error('19.0.2.63: %s action(s) still carry len() in their '
                      'context; the web client cannot open them', unsafe)
    if not all(wired.values()):
        _logger.error('19.0.2.63: batch-4 models not wired in the registry: %s',
                      wired)
