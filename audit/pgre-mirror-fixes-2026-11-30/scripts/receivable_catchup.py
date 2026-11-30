"""Bring the receivables of Park Residency (1), PBR I (65) and PBR II (66) the rest of the way to PGRE.

Plan <PGNUM_DIR>/catchup_plan.json (built from the PGRE copy sandbox18):
  payments     PGRE receipts posted after the sync paused {pgre payment id: pgre move id}: applied through the sync's
               own applier (read-only PGRE calls, duplicate guards, binding), hold lists respected
  fee_moves    PGRE fee invoices missing in Odoo, applied the same way
  fix_payment  Odoo payment whose amount was edited in PGRE but whose journal entry kept the old amount: re-posted
  raise        installments PGRE billed early and the buyer already paid: Odoo raises its own installment line now
               (amount and buyer must agree with PGRE) and the PGRE invoice is bound to it so the sync never copies it
  p2o, pgre_resid, pgre_partials   document map, PGRE residual per document, PGRE matches in PGRE order
Then every linked group of documents that still differs from PGRE is re-matched the way PGRE matched it, one group
per savepoint; a group is kept only if more documents agree with PGRE and none that agreed stops agreeing.
One transaction: rolls back unless COMMIT=1. Writes <PGNUM_OUT>/catchup_report.json.
"""
import json
import os
import re
from collections import defaultdict

from odoo.addons.sgc_pgre_sync.services import specs
from odoo.addons.sgc_pgre_sync.services.applier import PgreApplier
from odoo.addons.sgc_pgre_sync.services.applier_base import source_write_date_str
from odoo.addons.sgc_pgre_sync.services.pgre_remote import PgreRemote

COMMIT = os.environ.get("COMMIT") == "1"
SRC = os.environ.get("PGNUM_DIR", "/mnt/pgnum")
OUT = os.environ.get("PGNUM_OUT", "/mnt/out")
cr = env.cr  # noqa: F821
su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids,  # noqa: F821
                           "tracking_disable": True, "mail_notrack": True, "mail_create_nolog": True})
Move, Line, Partial = su["account.move"], su["account.move.line"], su["account.partial.reconcile"]
Inst, Binding, Param = su["sale.contract.installment"], su["pgre.sync.binding"], su["ir.config_parameter"]
plan = json.load(open(f"{SRC}/catchup_plan.json"))
rep = {"synced": [], "raised": [], "held": [], "groups_kept": [], "groups_rolled_back": [], "errors": []}


def out(*a):
    print("OUT", *a, flush=True)


def residuals(ids):
    cr.execute("""select l.move_id, round(sum(l.amount_residual), 2) from account_move_line l
                  join account_account a on a.id = l.account_id
                  where a.account_type = 'asset_receivable' and l.parent_state = 'posted' and l.move_id = any(%s)
                  group by 1""", [list(ids)])
    return {k: float(v) for k, v in cr.fetchall()}


def norm(name):
    return re.sub(r"[^a-z]", "", (name or "").lower())


def bound(model, pgre_id):
    b = Binding.get_binding(model, pgre_id)
    return b.vps_id if b else 0


try:
    # 1. receipts + fee invoices through the sync applier (read-only PGRE calls)
    remote = PgreRemote.from_env(su)
    remote.authenticate()
    applier = PgreApplier(su, remote, dry_run=False)
    for model, ids in (("account.payment", [int(i) for i in plan["payments"]]), ("account.move", plan["fee_moves"])):
        held = {int(i) for i in (Param.get_param(f"pgre_sync.hold.{model}") or "").replace(" ", "").split(",") if i.isdigit()}
        rows = [r for r in remote.read(model, ids, specs.source_fields(model)) if r["id"] not in held]
        counts = applier.apply_records(model, rows)
        rep["synced"].append({"model": model, "asked": len(ids), "on_hold": sorted(held & set(ids)), "counts": counts})
        out("sync", model, counts)
    su.flush_all()

    # 2. payments whose journal entry kept a pre-edit amount (PGRE edited the amount, the posted entry never followed)
    Pay = su["account.payment"]

    def repost(pay, amount):
        recv = pay.move_id.line_ids.filtered(lambda l: l.account_id.account_type == "asset_receivable")
        if abs(sum(recv.mapped("credit")) - sum(recv.mapped("debit")) - amount) < 0.01:
            return
        pay.action_draft()
        pay.write({"amount": amount})
        pay.action_post()
        recv = pay.move_id.line_ids.filtered(lambda l: l.account_id.account_type == "asset_receivable")
        assert abs(sum(recv.mapped("credit")) - amount) < 0.01, f"{pay.name} entry not {amount}"
        rep.setdefault("reposted", []).append({"payment": pay.name, "amount": amount})

    repost(Pay.browse(plan["fix_payment"]), plan["fix_amount"])
    for row in remote.read("account.payment", [int(i) for i in plan["payments"]], ["amount"]):
        vps = bound("account.payment", row["id"])
        if vps and Pay.browse(vps).exists():
            repost(Pay.browse(vps), row["amount"])
    su.flush_all()
    out("re-posted", rep.get("reposted"))

    # 3. installments PGRE billed early and the buyer paid: raise Odoo's own line now
    stamp = {x["id"]: source_write_date_str(x) for x in remote.read("account.move", [r["pgre_move"] for r in plan["raise"]],
                                                                    ["write_date"])}
    for r in plan["raise"]:
        line = Inst.browse(r["line"])
        why = (bound("account.move", r["pgre_move"]) not in (False, 0, line.invoice_id.id) and "PGRE invoice bound elsewhere") \
            or (abs(line.amount - r["amount"]) > 0.01 and f"line amount {line.amount}") \
            or (line.invoice_id.state == "posted" and f"line already on {line.invoice_id.name}")
        if why:
            rep["held"].append({"pgre": r["name"], "why": why})
            continue
        try:
            with cr.savepoint():
                inv = line.invoice_id if line.invoice_id.state == "draft" else None
                if not inv:
                    line._generate_invoices(post=False)
                    inv = line.invoice_id
                assert inv.state == "draft", f"no draft invoice for line {line.id}"
                if norm(inv.partner_id.commercial_partner_id.name) != norm(r["partner"]):
                    rep["held"].append({"pgre": r["name"], "why": f"buyer {inv.partner_id.name} != PGRE {r['partner']}"})
                    raise RuntimeError("skip")  # undo the generated draft
                inv.write({"invoice_date": r["date"]})
                assert abs(inv.amount_total - r["amount"]) < 0.01, f"{inv.name} amount {inv.amount_total}"
                inv.action_post()
                Binding.bind("account.move", r["pgre_move"], inv.id, stamp[r["pgre_move"]])
                rep["raised"].append({"pgre": r["name"], "odoo": inv.name, "company": inv.company_id.name,
                                      "amount": inv.amount_total, "date": r["date"]})
        except RuntimeError as exc:
            if str(exc) != "skip":
                raise
            su.invalidate_all()
    su.flush_all()
    out("raised", len(rep["raised"]), "held", rep["held"])
except Exception as exc:  # noqa: BLE001
    rep["errors"].append(str(exc).splitlines()[0][:400])
    out("ERROR", rep["errors"][-1])

if not rep["errors"]:
    try:
        # 4. document map: matched documents + what steps 1-3 just created
        o2p = {int(v): int(k) for k, v in plan["p2o"].items()}
        for pay_id, move_id in plan["payments"].items():
            vps = bound("account.payment", int(pay_id))
            if vps:
                o2p[su["account.payment"].browse(vps).move_id.id] = int(move_id)
        for pm in plan["fee_moves"] + [r["pgre_move"] for r in plan["raise"]]:
            vps = bound("account.move", pm)
            if vps:
                o2p[vps] = pm
        p2o = {p: o for o, p in o2p.items()}
        target = {o: plan["pgre_resid"][str(p)] for o, p in o2p.items() if str(p) in plan["pgre_resid"]}
        cur = residuals(target)
        ok = lambda o, r: abs(r.get(o, 0.0) - target[o]) <= 0.05  # noqa: E731
        agree_before = sum(ok(o, cur) for o in target)

        # PGRE matches between documents Odoo has; Odoo matches between PGRE-known documents
        pg = [(pid, p2o[d], p2o[c], amt) for pid, d, c, amt in plan["pgre_partials"] if d in p2o and c in p2o]
        cr.execute("""select r.id, dl.move_id, cl.move_id from account_partial_reconcile r
                      join account_move_line dl on dl.id = r.debit_move_id join account_move_line cl on cl.id = r.credit_move_id
                      join account_account a on a.id = dl.account_id where a.account_type = 'asset_receivable'
                      and dl.move_id = any(%s) and cl.move_id = any(%s)""", [list(target), list(target)])
        od = cr.fetchall()
        adj = defaultdict(set)
        for _p, d, c, _a in pg:
            adj[d].add(c), adj[c].add(d)
        for _r, d, c in od:
            adj[d].add(c), adj[c].add(d)

        # linked groups around every document that differs from PGRE
        seen, groups = set(), []
        for s in [o for o in target if not ok(o, cur)]:
            if s in seen:
                continue
            grp, todo = set(), [s]
            while todo:
                x = todo.pop()
                if x not in grp:
                    grp.add(x)
                    todo += [y for y in adj[x] if y in target and y not in grp]
            seen |= grp
            groups.append(grp)
        out("groups to re-match", len(groups), "documents", sum(len(g) for g in groups))

        for grp in groups:
            before = residuals(grp)
            try:
                with cr.savepoint():
                    Partial.browse([r for r, d, c in od if d in grp and c in grp]).exists().unlink()
                    su.flush_all()
                    su.invalidate_all()
                    lines = Line.search([("move_id", "in", list(grp)), ("parent_state", "=", "posted"),
                                         ("account_id.account_type", "=", "asset_receivable")])
                    left = {l.id: l.amount_residual for l in lines}
                    by_move = defaultdict(list)
                    for l in lines.sorted("id"):
                        by_move[l.move_id.id].append(l)
                    vals = []
                    for _pid, d, c, amt in pg:
                        if d not in grp or c not in grp:
                            continue
                        need = round(amt, 2)
                        for il in by_move[d]:
                            for cl in by_move[c]:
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
                    Partial.create(vals)
                    su.flush_all()
                    after = residuals(grp)
                    lost = [o for o in grp if ok(o, before) and not ok(o, after)]
                    gain = sum(ok(o, after) for o in grp) - sum(ok(o, before) for o in grp)
                    names = Move.browse(sorted(grp)).mapped("name")
                    if lost or gain <= 0:
                        rep["groups_rolled_back"].append({"documents": names, "would_lose": Move.browse(lost).mapped("name"),
                                                          "gain": gain})
                        raise RuntimeError("rollback group")
                    rep["groups_kept"].append({"documents": names, "now_agree": gain})
            except RuntimeError as exc:
                if str(exc) != "rollback group":
                    raise
                su.invalidate_all()

        # 5. full reconciles for lines now fully matched
        su.invalidate_all()
        touched = Line.search([("move_id", "in", list(set().union(*groups)) if groups else []),
                               ("account_id.account_type", "=", "asset_receivable"), ("full_reconcile_id", "=", False)])
        seen, fulls = set(), []
        for l in touched.filtered(lambda l: l.reconciled):
            if l.id in seen:
                continue
            group, todo = Line, l
            while todo:
                group |= todo
                todo = (todo.matched_debit_ids.debit_move_id | todo.matched_credit_ids.credit_move_id) - group
            seen |= set(group.ids)
            if all(g.reconciled for g in group) and not group.full_reconcile_id:
                fulls.append({"partial_reconcile_ids": [(4, p.id) for p in group.matched_debit_ids | group.matched_credit_ids],
                              "reconciled_line_ids": [(4, g.id) for g in group]})
        su["account.full.reconcile"].create(fulls)
        su.flush_all()

        # 6. checks
        now = residuals(target)
        agree_after = sum(ok(o, now) for o in target)
        cr.execute("""select count(*) from account_move m where m.move_type='out_invoice' and m.state='posted'
                      and m.company_id in (1,65,66)
                      and ((m.payment_state in ('paid','in_payment') and abs(m.amount_residual) > 0.01)
                        or (m.payment_state = 'not_paid' and abs(m.amount_residual - m.amount_total) > 0.01))""")
        bad_state = cr.fetchone()[0]
        rep["checks"] = {"documents": len(target), "agree_before": agree_before, "agree_after": agree_after,
                         "still_differ": sorted(Move.browse([o for o in target if not ok(o, now)]).mapped("name")),
                         "inconsistent_payment_states": bad_state, "full_reconciles": len(fulls)}
        out("groups kept", len(rep["groups_kept"]), "rolled back", len(rep["groups_rolled_back"]))
        out("agree with PGRE", agree_before, "->", agree_after, "of", len(target), "| inconsistent payment states", bad_state)
    except Exception as exc:  # noqa: BLE001
        rep["errors"].append(str(exc).splitlines()[0][:400])
        out("ERROR", rep["errors"][-1])

os.makedirs(OUT, exist_ok=True)
json.dump(rep, open(f"{OUT}/catchup_report.json", "w"), indent=1, default=str)
if COMMIT and not rep["errors"]:
    cr.commit()
    out("COMMITTED")
else:
    cr.rollback()
    out("ROLLED BACK")
