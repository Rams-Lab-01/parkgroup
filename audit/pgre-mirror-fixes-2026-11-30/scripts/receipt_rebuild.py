"""Re-apply customer receipts to invoices the way PGRE did, one group of linked documents at a time.

Input <PGNUM_DIR>/rebuild_plan.json, built from PGRE (sandbox18) with documents matched by project + unit:
  start   Odoo receivable residual of each document when the plan was made (group skipped if anything moved since)
  remove  Odoo matches (invoice move, receipt move, amount) between documents that both have a PGRE twin
  add     PGRE's matches (invoice move, receipt move, amount, PGRE partial id), in PGRE's order
  target  residual each document must end with (group rolled back otherwise)
Matches touching Odoo-only documents (generated installments, AR-MIG plug, agency receipts) are never removed.
Runs in `odoo shell`. Rolls back unless COMMIT=1. Writes <PGNUM_OUT>/rebuild_report.json.
"""
import json
import os

COMMIT = os.environ.get("COMMIT") == "1"
SRC = os.environ.get("PGNUM_DIR", "/mnt/pgnum")
OUT = os.environ.get("PGNUM_OUT", "/mnt/out")
cr = env.cr  # noqa: F821
su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids,  # noqa: F821
                           "tracking_disable": True, "mail_notrack": True})
Move, Partial = su["account.move"], su["account.partial.reconcile"]
plan = json.load(open(f"{SRC}/rebuild_plan.json"))
rep = {"done": 0, "removed": 0, "added": 0, "skipped": [], "errors": []}


def recv_lines(move):
    return move.line_ids.filtered(lambda l: l.account_id.account_type == "asset_receivable")


def residual(move_id):
    return round(sum(recv_lines(Move.browse(int(move_id))).mapped("amount_residual")), 2)


for n, g in enumerate(plan):
    changed = [d for d, v in g["start"].items() if abs(residual(d) - v) > 0.01]
    if changed:
        rep["skipped"].append({"group": n, "why": f"{len(changed)} documents changed since the plan"})
        continue
    try:
        with cr.savepoint():
            for d, c, amt in g["remove"]:
                parts = Partial.search([("debit_move_id.move_id", "=", int(d)), ("credit_move_id.move_id", "=", int(c)),
                                        ("debit_move_id.account_id.account_type", "=", "asset_receivable")])
                assert abs(sum(parts.mapped("amount")) - float(amt)) < 0.02, f"match {d}/{c} is {sum(parts.mapped('amount'))} not {amt}"
                parts.unlink()
                rep["removed"] += 1
            for i, c, amt, pid in g["add"]:
                inv, pay = Move.browse(int(i)), Move.browse(int(c))
                il = recv_lines(inv).filtered(lambda l: l.amount_residual > 0.005)
                pl = recv_lines(pay).filtered(lambda l: l.amount_residual < -0.005 and l.account_id in il.account_id)
                il = il.filtered(lambda l: l.account_id in pl.account_id)
                assert il and pl, f"PGRE match {pid}: no open receivable lines on the same account"
                before = residual(i)
                (il + pl).reconcile()
                applied = round(before - residual(i), 2)
                assert abs(applied - amt) < 0.02, f"PGRE match {pid}: Odoo applied {applied}, PGRE {amt}"
                rep["added"] += 1
            su.flush_all()
            off = [d for d, v in g["target"].items() if abs(residual(d) - v) > 0.05]
            assert not off, f"{len(off)} documents not at PGRE's balance"
        rep["done"] += 1
    except Exception as exc:  # noqa: BLE001
        su.invalidate_all()
        rep["errors"].append({"group": n, "error": str(exc).splitlines()[0][:300]})

# per-document check (owner rule: report splits / tiny residuals, never just totals)
cr.execute("""select count(*) filter (where abs(r) between 0.005 and 1) from (
                select sum(l.amount_residual) r from account_move_line l join account_account a on a.id=l.account_id
                where a.account_type='asset_receivable' and l.parent_state='posted' and l.company_id in (1,65,66) group by l.move_id) x""")
rep["tiny_residuals_after"] = cr.fetchone()[0]
print("OUT groups done", rep["done"], "skipped", len(rep["skipped"]), "errors", len(rep["errors"]),
      "matches removed", rep["removed"], "added", rep["added"], "tiny residuals", rep["tiny_residuals_after"], flush=True)
for e in rep["errors"][:8]:
    print("OUT ERR", e, flush=True)
os.makedirs(OUT, exist_ok=True)
json.dump(rep, open(f"{OUT}/rebuild_report.json", "w"), indent=1, default=str)
if COMMIT:
    cr.commit()
    print("OUT COMMITTED", flush=True)
else:
    cr.rollback()
    print("OUT ROLLED BACK", flush=True)
