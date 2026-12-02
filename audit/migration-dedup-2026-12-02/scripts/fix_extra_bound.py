"""Drop a sync-bound copy that differs from PGRE when an unbound Odoo copy equals PGRE (extra_bound_plan.py), keep the
exact copy and point the sync binding at it, so the PGRE entry is held once and the sync keeps following it.
Reconciliations of the dropped copy are re-made on the kept copy (same account and partner, both open).
EXTRA = csv bound_move,exact_move,pgre_move_id. Run in `odoo shell`; rolls back unless COMMIT=1.
"""
import csv
import os

su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids})  # noqa: F821
Move, Line, Bind = su["account.move"], su["account.move.line"], su["pgre.sync.binding"]
rows = [tuple(map(int, r)) for r in csv.reader(open(os.environ.get("EXTRA", "/tmp/extra.csv")))]
locked = lambda x: any(d and x.date <= d for c in x.company_id.parent_ids for d in (c.fiscalyear_lock_date, c.hard_lock_date))
todo, skipped = [], 0
for b, e, pid in rows:
    B, E = Move.browse(b), Move.browse(e)
    bind = Bind.search([("model", "=", "account.move"), ("pgre_id", "=", pid), ("vps_id", "=", b)])
    assert B.state == E.state == "posted" and len(bind) == 1, (b, e, pid)
    assert not Bind.search_count([("model", "=", "account.move"), ("vps_id", "=", e)]), e
    cps = []
    for l in B.line_ids:
        for p in l.matched_debit_ids | l.matched_credit_ids:
            o = p.credit_move_id if p.debit_move_id == l else p.debit_move_id
            if o.move_id != B:
                cps.append((l.account_id.id, l.partner_id.id, o.id))
    if B.statement_line_id or B.origin_payment_id or locked(B) or any(locked(Line.browse(o).move_id) for _, _, o in cps):
        skipped += 1
        continue
    todo.append((B, E, bind, cps))
drop = Move.browse([t[0].id for t in todo])
drop.line_ids.remove_move_reconcile()
for B, E, bind, cps in todo:
    bind.vps_id = E.id
drop.button_draft()
drop.with_context(force_delete=True).unlink()
re_made = left = 0
for B, E, bind, cps in todo:
    for acc, partner, oid in cps:
        o = Line.browse(oid)
        nl = E.line_ids.filtered(lambda x: x.account_id.id == acc and x.partner_id.id == partner and not x.reconciled)[:1]
        if nl and not o.reconciled and su["account.account"].browse(acc).reconcile:
            (nl | o).reconcile()
            re_made += 1
        else:
            left += 1
su.flush_all()
print("dropped", len(todo), "| skipped (statement/payment/locked)", skipped, "| reconciliations re-made", re_made, "| left open", left)
if os.environ.get("COMMIT") == "1":
    su.cr.commit()
    print("COMMITTED")
else:
    su.cr.rollback()
    print("ROLLED BACK")
