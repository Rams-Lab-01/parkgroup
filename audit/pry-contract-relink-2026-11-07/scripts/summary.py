"""Before/after per contract: Odoo now vs. after applying PGRE's allocation (installments vs fees)."""
import json, csv, io, subprocess
from openpyxl import load_workbook
from openpyxl.styles import Font
plan = json.load(open("plan.json"))
def q(sql):
    out = subprocess.run(["ssh", "vps-root", "docker exec -i sgc_rent_mt_db psql -U odoo_mt -d sgc_mt_parkgroup -X --csv"], input=sql, capture_output=True, text=True, encoding="utf-8", check=True).stdout
    return list(csv.DictReader(io.StringIO(out)))
FEES = ("dld", "admin", "oqood", "registration", "rak")
cur = {r["id"]: r for r in q("SELECT id, name, sale_price, total_paid, total_paid_fees, balance_due, round(collection_pct::numeric,2) pct, overall_payment_state st FROM sale_contract WHERE id IN (596,597,598,599,600,601);")}
ids = ",".join(str(x) for r in plan["contracts"] for x in r["invoice_links"] if x)
ref = {int(r["id"]): r["ref"] for r in q(f"SELECT id, coalesce(ref,'') ref FROM account_move WHERE id IN ({ids});")}
rows = []
for r in plan["contracts"]:
    k = cur[str(r["contract_id"])]
    inst = fee = 0.0
    for a in plan["allocations"]:
        if a["vps_invoice"] and a["vps_invoice"] in r["invoice_links"] and a["vps_payment"]:
            if any(f in ref[a["vps_invoice"]].lower() for f in FEES): fee += a["amount"]
            else: inst += a["amount"]
    blocked = sum(a["amount"] for a in plan["allocations"] if not a["vps_invoice"] and r["pgre"] in a["pgre_invoice_name"])
    price = float(k["sale_price"])
    rows.append([r["name"], r["unit"], r["pgre"], price, float(k["total_paid"]) - float(k["total_paid_fees"]), float(k["pct"]), float(k["balance_due"]), k["st"],
                 round(inst, 2), round(inst / price * 100, 2), round(price - inst, 2), round(fee, 2), round(blocked, 2)])
hdr = ["Contract", "Unit", "PGRE", "Price", "Odoo paid now (inst.)", "Odoo %", "Odoo balance", "Odoo status", "After fix paid (inst.)", "After %", "After balance", "Fees paid after", "Held: PGRE invoice missing in Odoo"]
for x in rows: print(x)
wb = load_workbook("review.xlsx")
ws = wb.create_sheet("Summary", 0)
ws.append(hdr)
for c in ws[1]: c.font = Font(bold=True)
for x in rows: ws.append(x)
for col in ws.columns: ws.column_dimensions[col[0].column_letter].width = 16
ws.column_dimensions["B"].width = 32
wb.save("review.xlsx")
