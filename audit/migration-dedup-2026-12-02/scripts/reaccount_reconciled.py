"""Move reconciled lines onto the account PGRE uses, keeping their reconciliations (closed groups only).

Input REC (csv: line_id,to_account,move_id) = reaccount_plan.py lines (run with reconciled lines allowed) restricted to
entries whose every reconciled line is matched only with lines that move to the same target account. Per group:
record the matches, unreconcile, move the account (SQL: the ORM refuses account changes on posted entries), then
reconcile the same groups again on the new account. Asserts every line ends as reconciled as it started.
Run in `odoo shell`; rolls back unless COMMIT=1.
"""
import csv
import os

su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids})  # noqa: F821
rows = [(int(a), int(b), int(c)) for a, b, c in csv.reader(open(os.environ.get("REC", "/tmp/rec_ok.csv")))]
to = {a: b for a, b, _ in rows}
L = su["account.move.line"].browse(list(to)).exists()
assert len(L) == len(rows) == int(os.environ.get("EXPECT", "0")), (len(L), len(rows))
assert set(L.mapped("parent_state")) == {"posted"}

# groups = connected lines through partials; all members must be in the plan with one target account
before = {l.id: (l.reconciled, round(l.amount_residual, 2)) for l in L}
parts = L.matched_debit_ids | L.matched_credit_ids
groups, seen = [], set()
for l in L.filtered(lambda x: x.matched_debit_ids or x.matched_credit_ids):
    if l.id in seen:
        continue
    g, todo = set(), [l]
    while todo:
        x = todo.pop()
        if x.id in g:
            continue
        g.add(x.id)
        for p in x.matched_debit_ids | x.matched_credit_ids:
            todo += [p.debit_move_id, p.credit_move_id]
    assert g <= set(to) and len({to[i] for i in g}) == 1, ("open group", sorted(g)[:5])
    seen |= g
    groups.append(sorted(g))

L.remove_move_reconcile()
su.flush_all()
for lid, acc in to.items():
    su.cr.execute("""update account_move_line l set account_id = %s,
        amount_residual = case when a.reconcile or a.account_type in ('asset_cash','liability_credit_card') then l.balance else 0 end,
        amount_residual_currency = case when a.reconcile or a.account_type in ('asset_cash','liability_credit_card') then l.amount_currency else 0 end,
        reconciled = false, matching_number = null
        from account_account a where a.id = %s and l.id = %s""", (acc, acc, lid))
su.invalidate_all()
for g in groups:
    su["account.move.line"].browse(g).reconcile()
su.flush_all()
su.invalidate_all()
L = su["account.move.line"].browse(list(to))
wrong = [l.id for l in L if l.account_id.id != to[l.id]]
lost = [l.id for l in L if before[l.id][0] and not l.reconciled]
print("lines", len(L), "| groups", len(groups), "| partials before", len(parts), "| account wrong", len(wrong), "| reconciled lost", len(lost))
assert not wrong and not lost
if os.environ.get("COMMIT") == "1":
    su.cr.commit()
    print("COMMITTED")
else:
    su.cr.rollback()
    print("ROLLED BACK")
