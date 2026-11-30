# odoo shell on the CLONE only: run the instalment cron with and without owner routing, roll back both.
import collections
from odoo import fields
P =env['property.project']
print('RES seeded', [(p.name, p.company_id.id, p.legal_company_id.id) for p in P.search([])])
Inst = env['sale.contract.installment']
DAYS = 60  # prod cron (5 days) already ran today; widen the window to see real cases

def run(label):
    top = env['account.move'].search([], order='id desc', limit=1).id
    lines = Inst.search([('due_date', '>=', fields.Date.today()), ('amount', '>', 0),
                         ('contract_id.state', 'in', ('spa_signed', 'certificate_issued', 'in_progress', 'handover')),  # server SOON_STATES
                         '|', ('invoice_id', '=', False), ('invoice_id.state', '=', 'cancel')])
    lines = lines.filtered(lambda l: l.due_date <= fields.Date.add(fields.Date.today(), days=DAYS))
    try:
        Inst._cron_generate_due_invoices(days_before=DAYS)
    except Exception as e:
        print('ERR', label, repr(e)[:300]); return
    new = collections.Counter(); linked = collections.Counter(); open_ = collections.Counter()
    for l in lines:
        proj = l.contract_id.property_id.project_id.name
        inv = l.invoice_id
        if not inv:
            open_[proj] += 1
        elif inv.id > top:
            new[(proj, inv.company_id.id)] += 1
        else:
            linked[(proj, inv.company_id.id)] += 1
    print('RES', label, 'window lines', len(lines))
    print('RES', label, 'new invoices (project, company)', dict(new))
    print('RES', label, 'linked to existing invoice', dict(linked))
    print('RES', label, 'left uninvoiced (twin review / skipped)', dict(open_))

sp = env.cr.savepoint(); run('WITH routing'); sp.rollback()
sp = env.cr.savepoint(); P.search([]).legal_company_id = False; run('BASE (no routing)'); sp.rollback()
owner = {p.id: p.legal_company_id for p in P.search([])}
drafts = env['account.move'].search([('move_type', '=', 'out_invoice'), ('state', '=', 'draft'), ('project_id', '!=', False)])
blocked = drafts.filtered(lambda m: owner.get(m.project_id.id) and owner[m.project_id.id] != m.company_id)
print('RES draft customer invoices refused by the guard on post:', len(blocked), round(sum(blocked.mapped('amount_total')), 2))
env.cr.rollback()
