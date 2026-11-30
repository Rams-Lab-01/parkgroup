# R4 purge (clone): fresh migrated DB, so cancelled entries are deleted, not kept (owner 27-28 Nov: "keep it clean").
# Deletes every cancelled account.move and account.payment, the intercompany documents built on them, and their sync
# bindings - except a binding whose PGRE record is still posted: it stays (dangling) so the sync runs its twin guard
# and asks instead of rebuilding a copy. Posted data must not change. COMMIT=1 sh r1_clone.sh shell r4_purge.py
# Needs /var/lib/odoo/pgre_bound_state.json (work5, from r4_fetch.py).
import json, os
cr = env.cr
q = lambda s, a=None: (cr.execute(s, a), cr.fetchall())[1]
fails = []


def gate(name, ok, detail=''):
    print('GATE', 'PASS' if ok else 'FAIL', name, detail)
    if not ok:
        fails.append(name)


PG = json.load(open('/var/lib/odoo/pgre_bound_state.json'))
mstate = PG['state']                                   # pgre move id -> state; missing = deleted in PGRE
pstate = {k: v[1] for k, v in PG['paymove'].items()}   # pgre payment id -> state
FP = """select l.company_id, l.account_id, l.partner_id, count(*), sum(l.debit), sum(l.credit), sum(l.amount_residual)
        from account_move_line l where l.parent_state='posted' group by 1,2,3"""
fp0 = set(q(FP))
DANG = """select count(*) from pgre_sync_binding b where b.model in ('account.move','account.payment') and b.vps_id<>0
     and not exists(select 1 from account_move m where b.model='account.move' and m.id=b.vps_id)
     and not exists(select 1 from account_payment p where b.model='account.payment' and p.id=b.vps_id)"""
dang0 = q(DANG)[0][0]
n_inst = q("select count(*) from sale_contract_installment i join account_move m on m.id=i.invoice_id where m.state='cancel'")[0][0]

M = env['account.move'].sudo().with_context(force_delete=True)
P = env['account.payment'].sudo().with_context(force_delete=True)
B = env['pgre.sync.binding'].sudo()
moves = M.search([('state', '=', 'cancel')])
pays = P.search([('state', '=', 'canceled')])
print('RES to delete: moves', len(moves), '| payments', len(pays))

# bindings: keep only those whose PGRE record is still live
live = lambda st: st not in (None, 'cancel', 'canceled', 'draft')
mb = B.search([('model', '=', 'account.move'), ('vps_id', 'in', moves.ids)])
pb = B.search([('model', '=', 'account.payment'), ('vps_id', 'in', pays.ids)])
lb = B.search([('model', '=', 'account.move.line'), ('vps_id', 'in', moves.line_ids.ids)])
drop = mb.filtered(lambda b: not live(mstate.get(str(b.pgre_id)))) | pb.filtered(lambda b: not live(pstate.get(str(b.pgre_id)))) | lb
kept = (mb | pb) - drop
for b in kept:
    b.note = 'R4 purge: copy deleted, PGRE record live - sync re-checks its twin'
print('RES bindings deleted', len(drop), '(line', len(lb), ') | kept dangling for PGRE-live records', len(kept))
drop.unlink()

ic = env['intercompany.document'].sudo().with_context(active_test=False).search(
    ['|', '|', '|', ('invoice_id', 'in', moves.ids), ('origin_move_id', 'in', moves.ids),
     ('counterpart_move_id', 'in', moves.ids), ('payment_id', 'in', pays.ids)])
print('RES intercompany documents deleted', len(ic))
cr.execute("delete from intercompany_document where id = any(%s)", (ic.ids,))   # ORM unlink refuses disputed/confirmed

pays.unlink()
moves = moves.exists()
for i in range(0, len(moves), 500):
    moves[i:i + 500].unlink()
env.invalidate_all()

gate('0 cancelled entries / payments left', not q("select 1 from account_move where state='cancel' union all select 1 from account_payment where state='canceled'"))
gate('posted lines per company, account, partner identical (balances and residuals)', set(q(FP)) == fp0)
dang1 = q(DANG)[0][0]
gate('dangling bindings = before + the kept ones only', dang1 == dang0 + len(kept), (dang0, len(kept), dang1))
print('RES instalments whose cancelled invoice was removed (now un-invoiced, Odoo schedule bills them):', n_inst)
if fails or os.environ.get('COMMIT') != '1':
    cr.rollback(); print('RES ROLLED BACK', fails)
else:
    cr.commit(); print('RES COMMITTED')
