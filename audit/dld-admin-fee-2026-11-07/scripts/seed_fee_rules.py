# Odoo shell. Fee rules per project, taken from PGRE's loan lines (most common amount per project, 8 Nov 2026).
# Only fills projects that have no rule yet. Products/accounts stay empty until Finance names them.
# Commits only with SEED_COMMIT=1.
import os

RULES = {
    'Park Residency': [('dld', 'percent', 4.0, 'after_booking'), ('oqood', 'fixed', 1050.0, 'after_booking'),
                       ('admin', 'fixed', 3500.0, 'after_booking')],
    'Park Beach Residence I': [('admin', 'fixed', 3000.0, 'after_booking'), ('registration', 'fixed', 3000.0, 'after_booking'),
                               ('rak', 'percent', 4.0, 'handover')],
    'Park Beach Residence II': [('admin', 'fixed', 3000.0, 'after_booking'), ('registration', 'fixed', 3000.0, 'after_booking'),
                                ('rak', 'percent', 4.0, 'handover')],
}
for name, rules in RULES.items():
    project = env['property.project'].search([('name', '=', name)])
    assert len(project) == 1, (name, len(project))
    if project.fee_rule_ids:
        print(name, 'already has', len(project.fee_rule_ids), 'rules - left as is'); continue
    project.fee_rule_ids = [(0, 0, {'sequence': i, 'fee_kind': k, 'amount_type': t, 'value': v, 'timing': w})
                            for i, (k, t, v, w) in enumerate(rules, 1)]
    print(name, '->', ', '.join('%s %s%s %s' % (r.fee_kind, r.value, '%' if r.amount_type == 'percent' else '', r.timing) for r in project.fee_rule_ids))
if os.environ.get('SEED_COMMIT') == '1':
    env.cr.commit(); print('COMMITTED')
else:
    env.cr.rollback(); print('ROLLED BACK')
