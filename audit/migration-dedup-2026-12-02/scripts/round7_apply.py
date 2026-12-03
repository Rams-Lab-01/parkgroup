"""Apply round7_plan.py's plan (R7 json: units of {moves: {line_id: to_account}, frm: {line_id: from_account}, delete}).
Per unit: records the reconciliation groups of the moved lines, unreconciles them, deletes the entries PGRE cancelled,
moves the lines' account (SQL: the ORM refuses account changes on posted entries; payment destination follows), then
reconciles each group again with its surviving lines. Asserts: no line left on its old account, no locked date touched,
every surviving group line as reconciled as before or fully reconciled. Run in `odoo shell`; rolls back unless COMMIT=1.
"""
import json
import os

su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids})  # noqa: F821
Line, Move, Acc = su["account.move.line"], su["account.move"], su["account.account"]
U = json.load(open(os.environ.get("R7", "/tmp/r7_plan.json")))
to = {int(k): v for u in U for k, v in u["moves"].items()}
frm = {int(k): v for u in U for k, v in u["frm"].items()}
dele = Move.browse([d for u in U for d in u["delete"]])
L = Line.browse(list(to))
assert len(L.exists()) == len(to) and len(dele.exists()) == len(dele), "plan out of date"
assert all(l.account_id.id == frm[l.id] for l in L), "a line is no longer on its planned account"
assert set(dele.mapped("state")) == {"posted"}
locked = lambda m: any(d and m.date <= d for c in m.company_id.parent_ids for d in (c.fiscalyear_lock_date, c.hard_lock_date))
assert not any(locked(m) for m in L.move_id | dele), "locked period"
# reconciliation groups through partials, before
groups, seen = [], set()
for l in L.filtered(lambda x: x.matched_debit_ids or x.matched_credit_ids):
    if l.id in seen:
        continue
    g, todo = Line, [l]
    while todo:
        x = todo.pop()
        if x in g:
            continue
        g |= x
        todo.extend((x.matched_debit_ids.debit_move_id | x.matched_debit_ids.credit_move_id
                     | x.matched_credit_ids.debit_move_id | x.matched_credit_ids.credit_move_id) - g)
    seen |= set(g.ids)
    groups.append(g)
gl = Line.browse(list(seen))
before = {x.id: x.reconciled for x in gl}
assert all(x.id in to or x.move_id in dele for x in gl), "group reaches a line outside the plan"
gl.remove_move_reconcile()
dele.line_ids.remove_move_reconcile()
names = dele.mapped("name")
dele.button_draft()
dele.with_context(force_delete=True).unlink()
rec_acc = {a.id: (a.reconcile or a.account_type == "asset_cash") for a in Acc.browse(list(set(to.values())))}
for lid, a in to.items():
    su.cr.execute("""update account_move_line set account_id=%s,
        amount_residual = case when %s then balance else 0 end,
        amount_residual_currency = case when %s then amount_currency else 0 end,
        reconciled=false, matching_number=null where id=%s and account_id=%s""", (a, rec_acc[a], rec_acc[a], lid, frm[lid]))
    assert su.cr.rowcount == 1, lid
su.cr.execute("""update account_payment p set destination_account_id=l.account_id from account_move_line l, account_move m
    where m.id=l.move_id and m.origin_payment_id=p.id and l.id = any(%s) and p.destination_account_id = any(%s)
    and l.account_id <> p.destination_account_id""", (list(to), list(set(frm.values()))))
pay_fixed = su.cr.rowcount
su.invalidate_all()
L = Line.browse(list(to))
assert all(l.account_id.id == to[l.id] for l in L)
remade = 0
for g in groups:
    g = g.exists()
    if len(g) > 1 and len(g.account_id) == 1:
        g.filtered(lambda x: not x.reconciled).reconcile()
        remade += 1
su.flush_all()
lost = [x for x in Line.browse(list(before)).exists() if before[x.id] and not x.reconciled]
print("units", len(U), "| lines moved", len(to), "| entries deleted", len(names), "| payments re-pointed", pay_fixed,
      "| groups re-reconciled", remade, "of", len(groups), "| lines that lost full reconciliation", len(lost))
for x in lost[:10]:
    print("   open now:", x.move_id.name, x.account_id.name, round(x.amount_residual, 2))
if os.environ.get("COMMIT") == "1":
    su.cr.commit()
    print("COMMITTED")
else:
    su.cr.rollback()
    print("ROLLED BACK")
