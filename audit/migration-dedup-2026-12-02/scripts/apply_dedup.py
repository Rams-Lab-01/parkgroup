"""Delete the migrated journal entries that PGRE does not hold posted (classify.py: CANCELLED_IN_PGRE, DUPLICATE with
lines equal to PGRE and to the kept copy), and move a duplicate's reconciliation onto its kept copy.

Run in `odoo shell` with /tmp/delete_ids.txt (comma-separated move ids) and /tmp/twins.csv (move,twin,class).
Rolls back unless COMMIT=1. Prints counts only.
"""
import csv
import os

su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids})  # noqa: F821
ids = [int(x) for x in open(os.environ.get("IDS", "/tmp/delete_ids.txt")).read().split(",") if x]
twin = {int(r[0]): (int(r[1]), r[2]) for r in csv.reader(open(os.environ.get("TWINS", "/tmp/twins.csv")))}
EXPECT = int(os.environ.get("EXPECT", "0"))

M = su["account.move"].browse(ids).exists()
assert len(M) == len(ids) == EXPECT, (len(M), len(ids), EXPECT)
assert set(M.mapped("state")) == {"posted"}, set(M.mapped("state"))
assert not M.filtered("statement_line_id") and not M.filtered("origin_payment_id")
for c in M.company_id:
    assert not c.fiscalyear_lock_date or min(M.filtered(lambda m: m.company_id == c).mapped("date")) > c.fiscalyear_lock_date, c.name

# reconciliations held by the lines that go
dset = set(M.line_ids.ids)
plan = []
for l in M.line_ids:
    parts = l.matched_debit_ids | l.matched_credit_ids
    cps = [(p.credit_move_id if p.debit_move_id == l else p.debit_move_id).id for p in parts]
    cps = [c for c in cps if c not in dset]
    if cps:
        plan.append((l.move_id.id, l.account_id.id, round(l.balance, 2), cps))

# intercompany documents keep their other side; only the link to a deleted entry is cleared (PGRE cancelled it)
ic = 0
for f in ("origin_move_id", "counterpart_move_id", "invoice_id"):
    docs = su["intercompany.document"].with_context(active_test=False).search([(f, "in", ids)])
    for d in docs:
        print("intercompany", d.name, "clears", f, d[f].name)
    docs.write({f: False})
    ic += len(docs)

M.button_draft()
M.with_context(force_delete=True).unlink()
su.flush_all()
assert not su["account.move"].browse(ids).exists()

moved = kept_open = 0
for mid, acc, bal, cps in plan:
    t, cls = twin[mid]
    cp = su["account.move.line"].browse(cps).exists().filtered(lambda x: not x.reconciled and x.account_id.id == acc)
    tl = su["account.move.line"].browse()
    if cls == "DUPLICATE" and t:
        tl = su["account.move"].browse(t).line_ids.filtered(
            lambda x: x.account_id.id == acc and round(x.balance, 2) == bal and not x.reconciled
            and not (x.matched_debit_ids | x.matched_credit_ids))[:1]
    if tl and cp and acc and su["account.account"].browse(acc).reconcile:
        (tl | cp).reconcile()
        moved += 1
    else:
        kept_open += 1
su.flush_all()
print("deleted", len(ids), "| intercompany links cleared", ic, "| reconciliations held", len(plan), "| moved to kept copy", moved, "| left open", kept_open)
if os.environ.get("COMMIT") == "1":
    su.cr.commit()
    print("COMMITTED")
else:
    su.cr.rollback()
    print("ROLLED BACK")
