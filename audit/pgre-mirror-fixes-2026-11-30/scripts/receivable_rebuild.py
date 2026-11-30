"""Make customer receivables in Park Residency (1), PBR I (65) and PBR II (66) follow PGRE, document by document.

Plan <PGNUM_DIR>/receivable_plan.json (built from PGRE sandbox18; documents matched by project + unit, number, date,
fuzzy partner):
  start       receivable residual of every touched document when the plan was made (abort if any moved since)
  released    Odoo matches (invoice move, receipt move, amount) between documents PGRE knows, or early/duplicate invoices
  adds        PGRE's matches (invoice move, receipt move, amount, PGRE partial id), applied in PGRE order at PGRE's amount
  cancel      16-Oct early-raised and duplicate installment invoices; the installment line is hung on PGRE's twin where
              PGRE bills that installment, otherwise the generator raises it again on its due date (Odoo schedule)
  plug        AR-MIG-2026-10-31 balancing entries; cancelled only with PLUG=1 (they offset the problem fixed here)
One transaction: rolls back unless COMMIT=1. Writes <PGNUM_OUT>/receivable_report.json.
"""
import json
import os
from collections import defaultdict

COMMIT = os.environ.get("COMMIT") == "1"
PLUG = os.environ.get("PLUG") == "1"
SRC = os.environ.get("PGNUM_DIR", "/mnt/pgnum")
OUT = os.environ.get("PGNUM_OUT", "/mnt/out")
cr = env.cr  # noqa: F821
su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids,  # noqa: F821
                           "tracking_disable": True, "mail_notrack": True})
Move, Line, Partial = su["account.move"], su["account.move.line"], su["account.partial.reconcile"]
Inst = su["sale.contract.installment"]
plan = json.load(open(f"{SRC}/receivable_plan.json"))
rep = {"errors": [], "checks": {}}


def out(*a):
    print("OUT", *a, flush=True)


def move_residuals(ids):
    cr.execute("""select l.move_id, round(sum(l.amount_residual), 2) from account_move_line l
                  join account_account a on a.id = l.account_id
                  where a.account_type = 'asset_receivable' and l.move_id = any(%s) group by 1""", [list(ids)])
    return {str(k): float(v) for k, v in cr.fetchall()}


try:
    # 1. nothing may have moved since the plan was made
    now = move_residuals([int(k) for k in plan["start"]])
    moved = [k for k, v in plan["start"].items() if abs(now.get(k, 0) - v) > 0.01]
    assert not moved, f"{len(moved)} documents changed since the plan, e.g. {moved[:5]}"

    # 2. release Odoo's own matches
    pairs = {(int(d), int(c)): float(a) for d, c, a in plan["released"]}
    cr.execute("""select r.id, dl.move_id, cl.move_id, r.amount from account_partial_reconcile r
                  join account_move_line dl on dl.id = r.debit_move_id join account_move_line cl on cl.id = r.credit_move_id
                  join account_account a on a.id = dl.account_id
                  where a.account_type = 'asset_receivable' and (dl.move_id, cl.move_id) in %s""", [tuple(pairs)])
    found = defaultdict(float)
    ids = []
    for pid, d, c, amt in cr.fetchall():
        found[(d, c)] += float(amt)
        ids.append(pid)
    off = [k for k, v in pairs.items() if abs(found[k] - v) > 0.02]
    assert not off, f"{len(off)} Odoo matches differ from the plan, e.g. {off[:3]}"
    Partial.browse(ids).unlink()
    su.flush_all()
    out("released", len(ids), "Odoo matches")

    # 3. PGRE's matches at PGRE's amount, in PGRE's order (split across receivable lines when a document has several)
    moves = {int(i) for i, c, a, p in plan["adds"]} | {int(c) for i, c, a, p in plan["adds"]}
    lines = Line.search([("move_id", "in", list(moves)), ("account_id.account_type", "=", "asset_receivable"),
                         ("parent_state", "=", "posted")])
    left = {l.id: l.amount_residual for l in lines}
    by_move = defaultdict(list)
    for l in lines.sorted("id"):
        by_move[l.move_id.id].append(l)
    vals = []
    for i, c, amt, pid in plan["adds"]:
        need = round(float(amt), 2)
        for il in by_move[int(i)]:
            for cl in by_move[int(c)]:
                if need < 0.005:
                    break
                if il.account_id != cl.account_id or left[il.id] < 0.005 or left[cl.id] > -0.005:
                    continue
                x = round(min(need, left[il.id], -left[cl.id]), 2)
                vals.append({"debit_move_id": il.id, "credit_move_id": cl.id, "amount": x,
                             "debit_amount_currency": x, "credit_amount_currency": x})
                left[il.id] -= x
                left[cl.id] += x
                need = round(need - x, 2)
        assert need < 0.02, f"PGRE match {pid}: {need} could not be applied"
    Partial.create(vals)
    su.flush_all()
    out("applied", len(plan["adds"]), "PGRE matches as", len(vals), "partials")

    # 4. close lines that are now fully matched, the way reconcile() does (one full reconcile per linked set)
    su.invalidate_all()
    touched = Line.search([("move_id", "in", [int(k) for k in plan["start"]]),
                           ("account_id.account_type", "=", "asset_receivable"), ("full_reconcile_id", "=", False)])
    seen, fulls = set(), []
    for l in touched.filtered(lambda l: l.reconciled):
        if l.id in seen:
            continue
        group, todo = Line, l
        while todo:
            group |= todo
            nxt = (todo.matched_debit_ids.debit_move_id | todo.matched_credit_ids.credit_move_id) - group
            todo = nxt
        seen |= set(group.ids)
        if all(g.reconciled for g in group) and not group.full_reconcile_id:
            fulls.append({"partial_reconcile_ids": [(4, p.id) for p in group.matched_debit_ids | group.matched_credit_ids],
                          "reconciled_line_ids": [(4, g.id) for g in group]})
    su["account.full.reconcile"].create(fulls)
    su.flush_all()
    out("full reconciles", len(fulls))

    # 5. cancel early-raised / duplicate installment invoices; hang the installment line on PGRE's twin
    hung = regen = 0
    for c in plan["cancel"]:
        inv = Move.browse(int(c["id"]))
        assert inv.state == "posted" and abs(inv.amount_residual - inv.amount_total) < 0.01, f"{inv.name} is not fully open"
        line = Inst.search([("invoice_id", "=", inv.id)])
        inv.button_draft()
        inv.button_cancel()
        if c["twin"]:
            twin = Move.browse(int(c["twin"]))
            assert not Inst.search_count([("invoice_id", "=", twin.id)]), f"twin {twin.name} already on a line"
            assert twin.company_id == inv.company_id and abs(twin.amount_total - inv.amount_total) < 0.02, twin.name
            line.invoice_id = twin
            if line and (not twin.sold_id or twin.sold_id.buyer_id.commercial_partner_id != twin.partner_id.commercial_partner_id):
                twin.sold_id = line.contract_id
            hung += 1
        else:
            regen += 1        # the line keeps the cancelled invoice: the daily generator re-raises it when due
    su.flush_all()
    out("cancelled", len(plan["cancel"]), "invoices:", hung, "lines on PGRE's twin,", regen, "left for the generator")

    # 6. the AR-MIG balancing entries
    if PLUG:
        plugs = Move.browse([int(k) for k in plan["plug"]])
        plugs.button_draft()
        plugs.button_cancel()
        out("AR-MIG entries cancelled", plugs.mapped("name"))

    # 7. checks: every PGRE-matched document vs PGRE, company totals, tiny residuals
    su.flush_all()
    res = move_residuals([int(k) for k in plan["pgre_resid"]])
    agree = sum(1 for k, v in plan["pgre_resid"].items() if abs(res.get(k, 0) - v) <= 0.05)
    cr.execute("""select l.company_id, round(sum(greatest(r,0)),2), round(sum(least(r,0)),2),
                         count(*) filter (where abs(r) between 0.005 and 1)
                  from (select l.company_id, l.move_id, sum(l.amount_residual) r from account_move_line l
                        join account_account a on a.id = l.account_id
                        where a.account_type = 'asset_receivable' and l.parent_state = 'posted' and l.company_id in (1, 65, 66)
                        group by 1, 2) l group by 1""")
    totals = {str(c): {"open_inv": float(i), "open_rec": float(r), "tiny": t} for c, i, r, t in cr.fetchall()}
    cr.execute("""select count(*) from account_move m where m.move_type='out_invoice' and m.state='posted' and m.company_id in (1,65,66)
                  and ((m.payment_state in ('paid','in_payment') and abs(m.amount_residual) > 0.01)
                    or (m.payment_state = 'not_paid' and abs(m.amount_residual - m.amount_total) > 0.01))""")
    rep["checks"] = {"documents_agreeing_with_pgre": agree, "of": len(plan["pgre_resid"]), "totals": totals,
                     "pgre_totals": plan["pgre_totals"], "invoices_with_inconsistent_payment_state": cr.fetchone()[0]}
    out("agree with PGRE", agree, "of", len(plan["pgre_resid"]))
    for co, t in totals.items():
        out("co", co, "open invoices", t["open_inv"], "PGRE", plan["pgre_totals"][co]["open_inv"],
            "| open receipts", t["open_rec"], "PGRE", plan["pgre_totals"][co]["open_rec"], "| tiny residuals", t["tiny"])
    out("inconsistent payment states", rep["checks"]["invoices_with_inconsistent_payment_state"])
except Exception as exc:  # noqa: BLE001
    rep["errors"].append(str(exc).splitlines()[0][:400])
    out("ERROR", rep["errors"][-1])

os.makedirs(OUT, exist_ok=True)
json.dump(rep, open(f"{OUT}/receivable_report.json", "w"), indent=1, default=str)
if COMMIT and not rep["errors"]:
    cr.commit()
    out("COMMITTED")
else:
    cr.rollback()
    out("ROLLED BACK")
