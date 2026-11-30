# odoo shell. P2 batch A: wrong-company instalment invoices dated after the 31-Oct cut-off (not in the AR-MIG plug).
# Per invoice: credit note today (cancel=True), unlink its instalment, re-run the instalment invoicing, which now
# runs in the owning company: it links the existing twin there, or raises the invoice there if none exists.
# IDS / COMMIT are filled in by the caller (sed). Output lines start with RES / ROW.
import collections
from odoo import fields
IDS = [__IDS__]
COMMIT = __COMMIT__
Move = env['account.move'].sudo(); Inst = env['sale.contract.installment'].sudo()
today = fields.Date.context_today(Move)
top = Move.search([], order='id desc', limit=1).id
moves = Move.browse(IDS)
partners = moves.partner_id

def ar():
    g = env['account.move.line'].sudo()._read_group(
        [('partner_id', 'in', partners.ids), ('account_id.account_type', '=', 'asset_receivable'),
         ('parent_state', '=', 'posted')], ['company_id'], ['balance:sum'])
    return {c.id: round(b, 2) for c, b in g}

before = ar()
stats = collections.Counter(); amounts = collections.defaultdict(float)
for m in moves:
    owner = m.sold_id.property_id.project_id._legal_company()
    if (m.state, m.payment_state, m.company_id.id) != ('posted', 'not_paid', 1) or owner == m.company_id \
            or abs(m.amount_residual - m.amount_total) > 0.005:
        stats['skip'] += 1
        print('ROW', m.name, 'SKIP', m.state, m.payment_state, m.company_id.id, owner.id); continue
    lines = Inst.search([('invoice_id', '=', m.id)])
    try:
        with env.cr.savepoint():
            refund = m._reverse_moves([{'date': today, 'ref': 'P2 %s: billed in %s, project %s is owned by %s (audit 2026-11-27)'
                                        % (m.name, m.company_id.name, m.sold_id.property_id.project_id.name, owner.name)}],
                                      cancel=True)
            assert refund.state == 'posted' and m.payment_state == 'reversed', (refund.state, m.payment_state)
            lines.write({'invoice_id': False})
            outcome = []
            for l in lines:
                l._generate_invoices(post=True)
                inv = l.invoice_id
                kind = 'REVIEW' if not inv else ('NEW' if inv.id > top else 'LINKED')
                if inv:
                    assert inv.company_id == owner, (inv.name, inv.company_id.id, owner.id)
                stats[kind] += 1; amounts[kind] += inv.amount_total if inv else l.amount
                outcome.append('%s %s co%s %s' % (kind, inv.name if inv else '-', inv.company_id.id if inv else '-',
                                                  inv.invoice_date if inv else ''))
            if not lines:
                stats['no_installment'] += 1; outcome.append('no instalment linked')
            stats['credited'] += 1; amounts['credited'] += m.amount_total
            print('ROW', m.name, m.partner_id.name, m.amount_total, '->', refund.name, '|', '; '.join(outcome))
    except Exception as e:
        stats['error'] += 1
        print('ROW', m.name, 'ERROR', repr(e)[:200])
after = ar()
print('RES counts', dict(stats))
print('RES amounts', {k: round(v, 2) for k, v in amounts.items()})
print('RES AR before', before)
print('RES AR after ', after)
print('RES AR delta ', {c: round(after.get(c, 0) - before.get(c, 0), 2) for c in set(before) | set(after)})
if COMMIT and not stats['error']:
    env.cr.commit(); print('RES COMMITTED')
else:
    env.cr.rollback(); print('RES ROLLED BACK', 'errors' if stats['error'] else 'dry run')
