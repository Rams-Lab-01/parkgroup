"""Read-only: compare 6 PRY contracts + unapplied synced receipts in prod against PGRE. Writes plan.json + schedule_compare.csv."""
import csv, io, json, subprocess
from pgre_env import c


def q(sql):
    out = subprocess.run(["ssh", "vps-root", "docker exec -i sgc_rent_mt_db psql -U odoo_mt -d sgc_mt_parkgroup -X --csv"],
                         input=sql, capture_output=True, text=True, encoding="utf-8", check=True).stdout
    return list(csv.DictReader(io.StringIO(out)))


CONTRACTS = [596, 597, 598, 599, 600, 601]
FEES = ("dld", "admin", "oqood", "registration", "rak")


def is_fee(n):
    return any(f in (n or "").lower() for f in FEES)


bind_mv = {int(r["pgre_id"]): int(r["vps_id"]) for r in q("SELECT pgre_id, vps_id FROM pgre_sync_binding WHERE model='account.move' AND vps_id IS NOT NULL;")}
_mig = {}
for r in q("SELECT id, name, amount_total FROM account_move WHERE move_type IN ('out_invoice','out_refund') AND state='posted' AND name ~ ' \[[A-Z]+\]$';"):
    _mig.setdefault((r["name"].rsplit(" [", 1)[0], round(float(r["amount_total"]), 2)), []).append(int(r["id"]))
_pg_inv = {}
_posted = {int(r["id"]) for r in q("SELECT id FROM account_move WHERE move_type IN ('out_invoice','out_refund') AND state='posted';")}
_live_pay = {}
for r in q("SELECT p.id, p.partner_id, m.date, p.amount, rp.name FROM account_payment p JOIN account_move m ON m.id=p.move_id JOIN res_partner rp ON rp.id=p.partner_id "
           "WHERE p.payment_type='inbound' AND p.state NOT IN ('canceled','draft','rejected');"):
    _live_pay.setdefault((r["name"].strip().lower(), r["date"], round(float(r["amount"]), 2)), []).append(int(r["id"]))
_live_ids = {i for v in _live_pay.values() for i in v}
_pg_pay = {}


def pay_map(pg_id):
    """PGRE receipt -> live Odoo receipt: binding when its target is live, else unique partner+date+amount twin."""
    if bind_pay.get(pg_id) in _live_ids:
        return bind_pay[pg_id]
    if pg_id not in _pg_pay:
        _pg_pay[pg_id] = c.read("account.payment", [pg_id], ["partner_id", "date", "amount"])[0]
    p = _pg_pay[pg_id]
    hit = _live_pay.get(((p["partner_id"] or [0, ""])[1].strip().lower(), p["date"], round(p["amount"], 2)), [])
    return hit[0] if len(hit) == 1 else None


def inv_map(pg_id, pg_name=None):
    """PGRE invoice -> Odoo id: sync binding first, else the migrated copy '<name> [TAG]' with the same amount (must be unique)."""
    if bind_mv.get(pg_id) in _posted:
        return bind_mv[pg_id]
    if pg_id not in _pg_inv:
        _pg_inv[pg_id] = c.read("account.move", [pg_id], ["name", "amount_total"])[0]
    m = _pg_inv[pg_id]
    hit = _mig.get((m["name"], round(m["amount_total"], 2)), [])
    return hit[0] if len(hit) == 1 else None


bind_pay = {int(r["pgre_id"]): int(r["vps_id"]) for r in q("SELECT pgre_id, vps_id FROM pgre_sync_binding WHERE model='account.payment' AND vps_id IS NOT NULL;")}

cons = q("SELECT c.id, c.name, c.property_id, p.name unit, c.sale_price, c.buyer_id, rp.name buyer "
         "FROM sale_contract c JOIN property_details p ON p.id=c.property_id JOIN res_partner rp ON rp.id=c.buyer_id "
         f"WHERE c.id IN ({','.join(map(str, CONTRACTS))}) ORDER BY c.id;")
plan = {"contracts": []}
sched_rows = []
ANY = ["|", ("active", "=", True), ("active", "=", False)]
for k in cons:
    unitno = k["unit"].split()[-1]
    pp = c.search_read("res.partner", ANY + [("name", "=ilike", k["buyer"])], ["id"])
    pc = [x for x in c.search_read("property.contract", [("partner_id", "in", [x["id"] for x in pp]), ("state", "!=", "cancel")],
                                   ["name", "property_id", "state", "loan_line_ids", "company_id"])
          if x["property_id"] and x["property_id"][1].split()[-1] == unitno and x["company_id"][0] == 6]
    if len(pc) != 1:
        print("!! no unique PGRE contract for", k["name"], k["unit"], [x["name"] for x in pc])
        continue
    pc = pc[0]
    ll = c.search_read("loan.line", [("id", "in", pc["loan_line_ids"])], ["name", "date", "amount", "invoice_id"], order="date,id")
    inst_pg = [ln for ln in ll if not is_fee(ln["name"])]
    inst_od = q(f"SELECT id, sequence, name, due_date, amount, invoice_id FROM sale_contract_installment WHERE contract_id={k['id']} ORDER BY due_date, sequence, id;")
    rec = {"contract_id": int(k["id"]), "name": k["name"], "unit": k["unit"], "property_id": int(k["property_id"]),
           "pgre": pc["name"], "pgre_state": pc["state"], "lines": [], "invoice_links": []}
    print(f"\n{k['name']} {k['unit']} | {k['buyer']} | PGRE {pc['name']} ({pc['state']}) | price {k['sale_price']} | "
          f"PGRE inst {len(inst_pg)} sum {sum(ln['amount'] for ln in inst_pg):,.2f} | Odoo inst {len(inst_od)} sum {sum(float(i['amount']) for i in inst_od):,.2f}")
    n_date = n_amt = 0
    for o, p in zip(inst_od, inst_pg):
        inv = inv_map(p["invoice_id"][0]) if p["invoice_id"] else None
        dd, da = o["due_date"] != p["date"], abs(float(o["amount"]) - p["amount"]) > 0.005
        n_date += dd
        n_amt += da
        rec["lines"].append({"inst_id": int(o["id"]), "old_date": o["due_date"], "new_date": p["date"], "amount_odoo": float(o["amount"]),
                             "amount_pgre": p["amount"], "invoice_id": inv, "pgre_invoice": p["invoice_id"][1] if p["invoice_id"] else ""})
        sched_rows.append([k["name"], k["unit"], pc["name"], o["name"], o["due_date"], p["date"], "DATE" if dd else "",
                           o["amount"], p["amount"], "AMOUNT" if da else "",
                           p["invoice_id"][1] if p["invoice_id"] else "", inv or ("MISSING IN ODOO" if p["invoice_id"] else "")])
    if len(inst_od) != len(inst_pg):
        print(f"   !! line count differs: Odoo {len(inst_od)} vs PGRE {len(inst_pg)}")
        rec["count_mismatch"] = [len(inst_od), len(inst_pg)]
    print(f"   date diffs {n_date}, amount diffs {n_amt}, PGRE invoiced inst {sum(1 for x in rec['lines'] if x['pgre_invoice'])}, "
          f"found in Odoo {sum(1 for x in rec['lines'] if x['invoice_id'])}")
    for ln in ll:
        if ln["invoice_id"]:
            v = inv_map(ln["invoice_id"][0])
            rec["invoice_links"].append(v)
            if not v:
                print("   !! PGRE invoice not in Odoo:", ln["invoice_id"][1])
    linked = [str(x) for x in rec["invoice_links"] if x] or ["0"]
    extra = q("SELECT m.id, m.name, m.amount_total, m.amount_residual, left(coalesce(m.ref,''),40) ref, m.partner_id FROM account_move m "
              f"WHERE m.state='posted' AND m.move_type='out_invoice' AND coalesce(m.manual_property_id,m.property_id)={k['property_id']} "
              f"AND m.id NOT IN ({','.join(linked)});")
    for e in extra:
        print("   ?? Odoo invoice on unit that is not on the PGRE deal:", dict(e))
    rec["extra_invoices"] = extra
    rec["_ll"] = ll
    plan["contracts"].append(rec)

# PGRE allocations touching the in-scope invoices or the unapplied receipts
unap = q("SELECT pay.id, m.name, m.date, pay.amount, pay.partner_id, rp.name partner, pay.manual_property_id mpid, b.pgre_id "
         "FROM account_payment pay JOIN account_move m ON m.id=pay.move_id JOIN pgre_sync_binding b ON b.model='account.payment' AND b.vps_id=pay.id "
         "JOIN res_partner rp ON rp.id=pay.partner_id WHERE pay.payment_type='inbound' AND pay.state='in_process' ORDER BY m.date, pay.id;")
scope_inv = {x for r in plan["contracts"] for x in r["invoice_links"] if x}
inv_pg_ids = [ln["invoice_id"][0] for r in plan["contracts"] for ln in r["_ll"] if ln["invoice_id"]]
pg_pay = c.search_read("account.payment", [("id", "in", [int(u["pgre_id"]) for u in unap])], ["move_id", "name", "state", "is_reconciled"])
mv_pg_ids = inv_pg_ids + [p["move_id"][0] for p in pg_pay]
lines = c.search_read("account.move.line", [("move_id", "in", mv_pg_ids), ("account_id.account_type", "=", "asset_receivable")], ["id"])
lids = [ln["id"] for ln in lines]
parts = c.search_read("account.partial.reconcile", ["|", ("debit_move_id", "in", lids), ("credit_move_id", "in", lids)],
                      ["debit_move_id", "credit_move_id", "amount"])
cred_mv = {ln["id"]: ln["move_id"][0] for ln in c.read("account.move.line", list({p["credit_move_id"][0] for p in parts}), ["move_id"])}
deb_mv = {ln["id"]: ln["move_id"] for ln in c.read("account.move.line", list({p["debit_move_id"][0] for p in parts}), ["move_id"])}
pmv = {p["move_id"][0]: (p["id"], p["name"]) for p in c.search_read("account.payment", [("move_id", "in", list(set(cred_mv.values())))], ["move_id", "name"])}
alloc = {}
for p in parts:
    pay = pmv.get(cred_mv[p["credit_move_id"][0]], (None, "?not a payment"))
    inv_pg, inv_name = deb_mv[p["debit_move_id"][0]]
    alloc[p["id"]] = {"pgre_payment": pay[0], "pgre_payment_name": pay[1], "pgre_invoice": inv_pg, "pgre_invoice_name": inv_name,
                      "amount": p["amount"], "vps_payment": pay_map(pay[0]) if pay[0] else None, "vps_invoice": inv_map(inv_pg)}
plan["allocations"] = list(alloc.values())
bad = [a for a in plan["allocations"] if not a["vps_payment"] or not a["vps_invoice"]]
print(f"\nPGRE allocations in scope: {len(plan['allocations'])}, unmapped to Odoo: {len(bad)}")
for a in bad:
    print("   unmapped:", a)
plan["unapplied"] = unap
print()
for u in unap:
    mine = [a for a in plan["allocations"] if a["vps_payment"] == int(u["id"])]
    pgp = next((p for p in pg_pay if p["id"] == int(u["pgre_id"])), None)
    print(f"RCPT {u['name']:18} {u['date']} {float(u['amount']):>11,.2f} {u['partner'][:28]:28} unit={u['mpid'] or '-':5} "
          f"PGRE {pgp and pgp['name']} {pgp and pgp['state']} -> " + "; ".join(f"{a['pgre_invoice_name']} {a['amount']:,.2f}" for a in mine))
for r in plan["contracts"]:
    r.pop("_ll", None)
json.dump(plan, open("plan.json", "w"), indent=1, default=str)
with open("schedule_compare.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["contract", "unit", "pgre_contract", "installment", "odoo_due", "pgre_due", "date_diff", "odoo_amount", "pgre_amount",
                "amount_diff", "pgre_invoice", "odoo_invoice_id"])
    w.writerows(sched_rows)
