from odoo import fields
print('RES seeded', [(p.name, p.legal_company_id.id) for p in env['property.project'].search([])])
# the 3 PINV commission invoices to GJ: would the guard now let them be re-posted?
moves = env['account.move'].search([('name', 'in', ('INV/2026/00033', 'INV/2026/00041', 'INV/2026/00042')), ('company_id', '=', 68)])
for m in moves:
    sp = env.cr.savepoint()
    try:
        m.button_draft(); m.action_post(); print('RES repost ok', m.name, m.state)
    except Exception as e:
        print('RES repost refused', m.name, str(e)[:160])
    sp.rollback()
env.cr.rollback()
