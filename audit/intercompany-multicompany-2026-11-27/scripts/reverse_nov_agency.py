# odoo shell on sgc_mt_parkgroup. Reverses the two NOVEMBER agency receipts posted by sgc_intercompany_pgre
# on 21 Nov (IC/2026/00002, IC/2026/00003). The July/Oct ones (00039, 00009) are held: the 23 Nov AR-MIG
# plug already offsets them at 31 Oct. Owner approval 27 Nov. Commits only if every check passes.
from odoo import fields
EXPECT = {85181: ('BP/2026/11/0005 [PRED]', 65), 85182: ('TA/2026/11/0001', 1),
          85185: ('BP/2026/11/0006 [PRED]', 65), 85186: ('TA/2026/11/0002', 1)}
Move = env['account.move'].sudo()
moves = Move.browse(list(EXPECT))
for m in moves:
    name, co = EXPECT[m.id]
    assert (m.name, m.company_id.id, m.state) == (name, co, 'posted'), (m.id, m.name, m.company_id.id, m.state)
    assert not m.reversal_move_ids, ('already reversed', m.name)
docs = env['intercompany.document'].sudo().search([('name', 'in', ('IC/2026/00002', 'IC/2026/00003'))])
assert len(docs) == 2 and set((docs.origin_move_id | docs.counterpart_move_id).ids) == set(EXPECT), docs.read(['name'])
invoices = docs.invoice_id
before = {i.name: (i.payment_state, i.amount_residual) for i in invoices}

moves.line_ids.filtered('reconciled').remove_move_reconcile()
today = fields.Date.context_today(Move)
for m in moves:
    with env.cr.savepoint():
        rev = m.with_company(m.company_id)._reverse_moves(
            default_values_list=[{'date': today, 'ref': 'Reversal of %s - wrong agency receipt %s (audit 2026-11-27)'
                                  % (m.name, docs.filtered(lambda d: m in (d.origin_move_id | d.counterpart_move_id)).name)}],
            cancel=True)
        assert rev.state == 'posted' and abs(sum(rev.line_ids.mapped('balance')) ) < 0.01
        for acc in m.line_ids.account_id:
            net = sum((m.line_ids | rev.line_ids).filtered(lambda l: l.account_id == acc).mapped('balance'))
            assert abs(net) < 0.01, (m.name, acc.display_name, net)
        print('RES reversed', m.name, '->', rev.name, rev.date)

f = docs._fields
vals = {'origin_settlement_state': 'reversed', 'counterpart_settlement_state': 'reversed', 'agreement_state': 'disputed'}
if f['difference_reason'].type == 'char':
    vals['difference_reason'] = 'reversed_wrong_agency_2026-11-27'
docs.write(vals)
if hasattr(docs, 'message_post'):
    for d in docs:
        d.message_post(body='Agency entries reversed 27 Nov 2026: posted by the agency hook with a self-partner payable '
                            'in PRED and Admin Payables as receivable in PRES; PGRE has no such entries. See '
                            'audit/intercompany-multicompany-2026-11-27.')
invoices.invalidate_recordset()
print('RES invoices before', before)
print('RES invoices after', {i.name: (i.payment_state, i.amount_residual) for i in invoices})
env.cr.commit()
print('RES committed')
