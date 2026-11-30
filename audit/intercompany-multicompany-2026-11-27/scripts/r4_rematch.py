# R4 re-match (clone): a reconciliation lost because its counterpart was cancelled as an extra copy moves to the kept
# copy of the same PGRE line (same company, account, partner where set, date and amount). Before-state = r1_after_r1.
# COMMIT=1 sh r1_clone.sh shell r4_rematch.py
import collections, os
cr = env.cr
cr.execute("create extension if not exists dblink")
cr.execute("""
create temp table lost as
select * from dblink('dbname=r1_after_r1 user=odoo', $$
  select p.id, p.amount, il.id, il.move_id, cl.id, cl.move_id, cl.company_id, cl.account_id, cl.partner_id, cl.date, cl.balance
  from account_partial_reconcile p
  join account_move_line il on il.id in (p.debit_move_id, p.credit_move_id)
  join account_move im on im.id=il.move_id and im.move_type in ('out_invoice','in_invoice','out_refund','in_refund')
  join account_move_line cl on cl.id in (p.debit_move_id, p.credit_move_id) and cl.id<>il.id $$)
  as t(pid int, amount numeric, inv_line int, inv_move int, c_line int, c_move int, co int, acc int, partner int, d date, bal numeric)""")
cr.execute("""delete from lost l using account_move m where m.id=l.c_move and m.state='posted'""")   # counterpart still alive
cr.execute("""delete from lost l using account_move m where m.id=l.inv_move and m.state<>'posted'""")  # invoice itself cancelled
cr.execute("select count(*), count(distinct inv_move), coalesce(sum(amount),0) from lost")
print('RES lost reconciliations', cr.fetchone())
cr.execute("""select l.pid, l.amount, l.inv_line, l.inv_move, l.c_line, a.name->>'en_US', l.co, l.partner, l.d, l.bal from lost l
              join account_account a on a.id=l.acc order by l.inv_move, l.pid""")
lost = cr.fetchall()
used = set()
ok, miss = 0, []
AML = env['account.move.line'].sudo()
for pid, amount, inv_line, inv_move, c_line, acc_name, co, partner, d, bal in lost:
    cr.execute("""select l.id from account_move_line l
                  where l.parent_state='posted' and l.company_id=%s and l.balance=%s and l.amount_residual<>0
                    and l.account_id=(select account_id from account_move_line where id=%s)
                    and (l.partner_id=%s or l.partner_id is null or %s is null)
                  order by (l.date=%s) desc, (abs(l.date-%s::date)<=7) desc, (l.partner_id is not distinct from %s) desc, l.date, l.id""",
               (co, bal, inv_line, partner, partner, d, d, partner))
    cand = [r[0] for r in cr.fetchall() if r[0] not in used]
    if not cand:
        miss.append((inv_move, c_line, acc_name, str(d), float(bal)))
        continue
    try:
        with cr.savepoint():
            AML.browse([inv_line, cand[0]]).reconcile()
        cr.execute("select amount_residual from account_move_line where id=%s", (cand[0],))
        if abs(cr.fetchone()[0]) < 0.005:      # fully used; a payment split over several invoices stays available
            used.add(cand[0])
        ok += 1
    except Exception as e:
        miss.append((inv_move, c_line, acc_name, str(d), float(bal), str(e)[:100]))
print('RES re-matched', ok, 'of', len(lost), '| not found', len(miss))
for m in miss[:25]:
    print('MISS', m)
if os.environ.get('COMMIT') == '1':
    cr.commit(); print('RES COMMITTED')
else:
    cr.rollback(); print('RES ROLLED BACK')
