# Odoo shell: create the PGRE invoices the sync skipped after an error, then apply the receipts PGRE applies to them.
# PGRE is READ ONLY (search_read/read via PgreRemote). Never removes an existing match. Commits only with UNBLOCK_COMMIT=1.
import os, re
from collections import Counter, defaultdict
from odoo import fields
from odoo.addons.sgc_pgre_sync.services import specs
from odoo.addons.sgc_pgre_sync.services.pgre_remote import PgreRemote
from odoo.addons.sgc_pgre_sync.services.applier import PgreApplier

COMMIT = os.environ.get("UNBLOCK_COMMIT") == "1"
ids = [int(x) for x in open("/tmp/relink/unbal_ids.txt").read().split()]
DRAFT_TWINS = {18548: (33831, 599)}  # INV/2026/00564 [PRES] (draft) = PGRE #33831 (posted, paid); contract SC/2026/00504 (311)
remote = PgreRemote.from_env(env)
remote.authenticate()
Move, Pay, AML, B = env["account.move"], env["account.payment"], env["account.move.line"], env["pgre.sync.binding"]
partials_before = env["account.partial.reconcile"].search_count([])
pre_bind = set(B.search([("model", "=", "account.move"), ("pgre_id", "in", ids)]).ids)

# 1. replay through the live applier
rows = list(remote.search_read("account.move", [("id", "in", ids)] + specs.source_domain("account.move"), specs.source_fields("account.move"),
                               order=specs.source_order("account.move"), context=specs.source_context("account.move")))
applier = PgreApplier(env, remote, dry_run=False)
res = Counter()
for r in rows:
    res.update({k: v for k, v in applier.apply_records("account.move", [r]).items() if v})
print("1. replay", dict(res))
new_b = B.search([("model", "=", "account.move"), ("pgre_id", "in", ids), ("id", "not in", list(pre_bind))])
inv_pg = {b.vps_id: b.pgre_id for b in new_b if Move.browse(b.vps_id).move_type == "out_invoice" and Move.browse(b.vps_id).state == "posted"}

# 2. draft migrated twins that PGRE has posted
for mid, (pg, cid) in DRAFT_TWINS.items():
    m = Move.browse(mid)
    if m.state == "draft":
        m.sold_id = cid
        m.action_post()
    inv_pg[mid] = pg
print("2. invoices in scope", len(inv_pg))

# 3. contract + installment link (only when unambiguous)
linked = 0
for mid in inv_pg:
    m = Move.browse(mid)
    unit = m.manual_property_id or m.property_id
    if not m.sold_id and unit:
        ks = env["sale.contract"].search([("property_id", "=", unit.id), ("state", "not in", ("cancel", "cancelled", "draft"))])
        if len(ks) == 1:
            m.sold_id = ks.id
    mm = re.search(r"Installment (\d+)\s*$", m.ref or "")
    if m.sold_id and mm:
        inst = m.sold_id.installment_ids.filtered(lambda i: i.name == "Installment %s" % mm.group(1) and not i.invoice_id
                                                 and abs(i.amount - m.amount_total) < 0.01)
        if len(inst) == 1:
            inst.invoice_id = m.id
            linked += 1
print("3. installments linked", linked)

# 4. PGRE matching on these invoices -> Odoo receipts (binding to a live receipt, else unique partner+date+amount twin)
pg_lines = list(remote.search_read("account.move.line", [("move_id", "in", list(inv_pg.values())), ("account_id.account_type", "=", "asset_receivable")], ["id", "move_id"]))
pg_line_move = {l["id"]: l["move_id"][0] for l in pg_lines}
parts = list(remote.search_read("account.partial.reconcile", [("debit_move_id", "in", list(pg_line_move))], ["debit_move_id", "credit_move_id", "amount"]))
cred = {l["id"]: l["move_id"][0] for l in list(remote.read("account.move.line", list({p["credit_move_id"][0] for p in parts}), ["move_id"]))}
pg_pays = {p["move_id"][0]: p for p in list(remote.search_read("account.payment", [("move_id", "in", list(set(cred.values())))], ["move_id", "partner_id", "date", "amount", "name"]))}
odoo_by_pg = {v: k for k, v in inv_pg.items()}


def recv(move):
    return move.line_ids.filtered(lambda l: l.account_id.account_type == "asset_receivable")


def pay_map(p):
    b = B.search([("model", "=", "account.payment"), ("pgre_id", "=", p["id"])], limit=1)
    if b and Pay.browse(b.vps_id).exists() and Pay.browse(b.vps_id).state not in ("canceled", "draft", "rejected"):
        return Pay.browse(b.vps_id)
    hit = Pay.search([("payment_type", "=", "inbound"), ("state", "not in", ("canceled", "draft", "rejected")), ("date", "=", p["date"]),
                      ("amount", "=", p["amount"]), ("partner_id.name", "=ilike", (p["partner_id"] or [0, ""])[1].strip())])
    return hit if len(hit) == 1 else None


todo, report = {}, []
for pr in parts:
    inv = Move.browse(odoo_by_pg[pg_line_move[pr["debit_move_id"][0]]])
    p = pg_pays.get(cred[pr["credit_move_id"][0]])
    pay = pay_map(p) if p else None
    if not pay:
        report.append(("NO RECEIPT IN ODOO", inv.name, p and p["name"], pr["amount"]))
        continue
    todo[(inv.id, pay.id)] = todo.get((inv.id, pay.id), 0) + pr["amount"]

applied = 0.0
while todo:
    done = None
    for (i, p), amt in todo.items():
        il, pl = recv(Move.browse(i)), recv(Pay.browse(p).move_id)
        if len(il) != 1 or len(pl) != 1 or il.account_id != pl.account_id:
            done, why = (i, p), "ACCOUNT MISMATCH"
            break
        if abs(min(il.amount_residual, -pl.amount_residual) - amt) < 0.005:
            (il | pl).reconcile()
            done, why = (i, p), "APPLIED"
            applied += amt
            break
    if not done:  # remaining pairs cannot take their exact PGRE amount without moving another match
        for (i, p), amt in todo.items():
            report.append(("NOT ENOUGH OPEN (already used elsewhere)", Move.browse(i).name, Pay.browse(p).name, amt,
                           round(recv(Move.browse(i)).amount_residual, 2), round(-recv(Pay.browse(p).move_id).amount_residual, 2)))
        break
    report.append((why, Move.browse(done[0]).name, Pay.browse(done[1]).name, todo.pop(done)))

env.flush_all()
c = Counter(r[0] for r in report)
print("4. matching:", dict(c), "applied", round(applied, 2))
for r in report:
    if r[0] != "APPLIED":
        print("   ", r)
assert env["account.partial.reconcile"].search_count([]) >= partials_before, "a match was removed"
ks = Move.browse(list(inv_pg)).sold_id
for k in ks:
    print("   ", k.name, k.property_id.name, "paid", round(k.total_paid - k.total_paid_fees, 2), "pct", round(k.collection_pct, 2), k.overall_payment_state)
if COMMIT:
    env.cr.commit(); print("COMMITTED")
else:
    env.cr.rollback(); print("ROLLED BACK")
