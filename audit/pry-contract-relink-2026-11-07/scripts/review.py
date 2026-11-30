"""Read-only: turn plan.json into the owner review workbook (current Odoo vs PGRE, per invoice and per receipt)."""
import csv, io, json, subprocess, sys
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

OUT = sys.argv[1]


def q(sql):
    out = subprocess.run(["ssh", "vps-root", "docker exec -i sgc_rent_mt_db psql -U odoo_mt -d sgc_mt_parkgroup -X --csv"],
                         input=sql, capture_output=True, text=True, encoding="utf-8", check=True).stdout
    return list(csv.DictReader(io.StringIO(out)))


plan = json.load(open("plan.json"))
alloc = [a for a in plan["allocations"] if a["vps_payment"] and a["vps_invoice"]]
inv_ids = {a["vps_invoice"] for a in alloc} | {x for r in plan["contracts"] for x in r["invoice_links"] if x}
pay_ids = {a["vps_payment"] for a in alloc} | {int(u["id"]) for u in plan["unapplied"]}
ids = lambda s: ",".join(map(str, sorted(s))) or "0"

inv = {int(r["id"]): r for r in q(f"SELECT id, name, state, amount_total, amount_residual, payment_state, sold_id, coalesce(manual_property_id,property_id) unit, partner_id FROM account_move WHERE id IN ({ids(inv_ids)});")}
cur_pay = None
pay = {int(r["id"]): r for r in q(f"SELECT p.id, m.name, m.date, p.amount, p.state, p.manual_property_id unit, p.partner_id, p.move_id FROM account_payment p JOIN account_move m ON m.id=p.move_id WHERE p.id IN ({ids(pay_ids)});")}
cur = q(f"""SELECT pr.id, dm.id inv_id, dm.name inv, cp.id pay_id, cm.name pay, pr.amount
 FROM account_partial_reconcile pr
 JOIN account_move_line dl ON dl.id=pr.debit_move_id JOIN account_move dm ON dm.id=dl.move_id
 JOIN account_move_line cl ON cl.id=pr.credit_move_id JOIN account_move cm ON cm.id=cl.move_id
 LEFT JOIN account_payment cp ON cp.move_id=cm.id
 WHERE dm.id IN ({ids(inv_ids)}) OR cp.id IN ({ids(pay_ids)});""")
key = lambda i, p: (int(i), int(p) if p else None)
want = {}
for a in alloc:
    want[key(a["vps_invoice"], a["vps_payment"])] = want.get(key(a["vps_invoice"], a["vps_payment"]), 0) + a["amount"]
have = {}
for r in cur:
    have[key(r["inv_id"], r["pay_id"])] = have.get(key(r["inv_id"], r["pay_id"]), 0) + float(r["amount"])

wb = Workbook()
bold, red, grn = Font(bold=True), PatternFill("solid", fgColor="FDE2E2"), PatternFill("solid", fgColor="E2F5E6")


def sheet(title, header, rows, flag_col=None):
    ws = wb.create_sheet(title)
    ws.append(header)
    for c in ws[1]:
        c.font = bold
    for r in rows:
        ws.append(r)
        if flag_col is not None and r[flag_col]:
            for c in ws[ws.max_row]:
                c.fill = red if str(r[flag_col]).startswith(("CHANGE", "REMOVE", "MISSING", "NOT", "DATE", "AMOUNT")) else grn
    ws.freeze_panes = "A2"
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = min(45, max(10, *(len(str(c.value or "")) + 2 for c in col)))
    return ws


# 1. allocation: PGRE target vs Odoo now, per invoice x receipt
rows = []
for k in sorted(set(want) | set(have), key=lambda k: (inv.get(k[0], {}).get("name", ""), k[1] or 0)):
    i, p = k
    w, h = round(want.get(k, 0), 2), round(have.get(k, 0), 2)
    if i not in inv_ids and (p not in pay_ids):
        continue
    act = "OK" if abs(w - h) < 0.005 else ("ADD" if h == 0 else "REMOVE" if w == 0 else "CHANGE")
    scope = next((r["name"] for r in plan["contracts"] if i in r["invoice_links"]), "other buyer")
    rows.append([scope, inv.get(i, {}).get("name", i), pay.get(p, {}).get("name", p if p else "(journal entry)"), h, w, act])
rows.sort(key=lambda r: (r[0] == "other buyer", r[0], r[1]))
sheet("Allocation", ["Contract", "Invoice (Odoo)", "Receipt (Odoo)", "Odoo applies now", "PGRE applies", "Action"], rows, 5)
plan["actions"] = {"remove": [r for r in cur if key(r["inv_id"], r["pay_id"]) in {k for k in have if abs(want.get(k, 0) - have[k]) >= 0.005}],
                   "add": [{"inv": k[0], "pay": k[1], "amount": round(v, 2)} for k, v in want.items() if abs(v - have.get(k, 0)) >= 0.005]}

# 2. schedule
srows = []
for r in csv.reader(open("schedule_compare.csv", encoding="utf-8")):
    srows.append(r)
sheet("Schedule", srows[0], srows[1:], 6)

# 3. invoices on each contract
irows = []
for r in plan["contracts"]:
    for v in r["invoice_links"]:
        m = inv.get(v) if v else None
        irows.append([r["name"], r["unit"], r["pgre"], m["name"] if m else "MISSING IN ODOO", m and m["state"], m and float(m["amount_total"]),
                      m and float(m["amount_residual"]), "linked" if m and m["sold_id"] == str(r["contract_id"]) else "LINK TO CONTRACT" if m else "MISSING"])
    for e in r["extra_invoices"]:
        if int(e["id"]) not in inv_ids:
            irows.append([r["name"], r["unit"], r["pgre"], e["name"], "posted", float(e["amount_total"]), float(e["amount_residual"]), "NOT ON THE PGRE DEAL"])
sheet("Invoices", ["Contract", "Unit", "PGRE contract", "Odoo invoice", "State", "Amount", "Open", "Action"], irows, 7)

# 4. unapplied receipts
urows = []
for u in plan["unapplied"]:
    t = [a for a in alloc if a["vps_payment"] == int(u["id"])]
    miss = [a for a in plan["allocations"] if a["vps_payment"] == int(u["id"]) and not a["vps_invoice"]]
    urows.append([u["name"], u["date"], float(u["amount"]), u["partner"], u["mpid"] or "NO UNIT",
                  "; ".join(f"{inv[a['vps_invoice']]['name']} {a['amount']:,.2f}" for a in t) or "PGRE applies it to nothing",
                  "MISSING invoice in Odoo: " + "; ".join(a["pgre_invoice_name"] for a in miss) if miss else ""])
sheet("Unapplied receipts", ["Receipt", "Date", "Amount", "Partner", "Unit", "PGRE applies it to", "Blocker"], urows, 6)
del wb["Sheet"]
wb.move_sheet("Allocation", offset=1)
wb.save(OUT)
json.dump(plan, open("plan.json", "w"), indent=1, default=str)
print("allocation rows", len(rows), {a: sum(1 for r in rows if r[5] == a) for a in ("OK", "ADD", "REMOVE", "CHANGE")})
print("invoices", len(irows), "unapplied receipts", len(urows))
