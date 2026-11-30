"""Export the authoritative SPA installment schedule from pgre.odoo.com (read-only).

Schedule source: crm.lead.filtered_loan_line_ids (loan.line) at SPA/Oqood stage.
Writes:
  data/spa_schedule.csv     one row per (lead, installment)
  data/spa_groups.csv       group summary (signature -> size, plan names)
Amounts/dates are the binding SPA values; the group signature lets us bulk-apply.
"""
from __future__ import annotations
import csv, sys
from collections import defaultdict, Counter
sys.path.insert(0, r"C:\Parkgroup Data\odoo_mcp")
from dotenv import load_dotenv  # noqa: E402
load_dotenv(r"C:\Parkgroup Data\odoo_mcp\.env")
from pgre_client import OdooClient  # noqa: E402

OUT = r"C:\Parkgroup Data\odoo_mcp\data"
import os
os.makedirs(OUT, exist_ok=True)


def main():
    c = OdooClient()
    leads = c.search_read("crm.lead", [("stage_id.name", "in", ["SPA", "Oqood"])],
                          ["id", "name", "partner_id", "property_id", "payment_plan_id", "date_payment",
                           "stage_id"], limit=0)
    lead_by_id = {l["id"]: l for l in leads}
    lead_ids = list(lead_by_id)
    # Canonical SPA schedule = filtered_loan_line_ids (the set the SPA report renders)
    fl = c.read("crm.lead", lead_ids, ["filtered_loan_line_ids"])
    filt = {r["id"]: (r["filtered_loan_line_ids"] or []) for r in fl}
    all_line_ids = sorted({i for v in filt.values() for i in v})
    line_by_id = {}
    B = 2000
    for i in range(0, len(all_line_ids), B):
        for r in c.read("loan.line", all_line_ids[i:i + B],
                        ["lead_id", "name", "percentage", "date", "amount", "invoice_id",
                         "payment_state", "amount_residual"]):
            line_by_id[r["id"]] = r
    by_lead = defaultdict(list)
    for lid, ids in filt.items():
        for i in ids:
            if i in line_by_id:
                by_lead[lid].append(line_by_id[i])
    for k in by_lead:
        by_lead[k].sort(key=lambda r: (r["date"] or ""))

    # rows
    path = os.path.join(OUT, "spa_schedule.csv")
    n = 0
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["lead_id","unit","partner","plan","sn","name","percentage","due_date","amount",
                    "invoice","payment_state","amount_residual"])
        for lid, lss in by_lead.items():
            L = lead_by_id[lid]
            unit = (L.get("property_id") or ["",""])[1]
            partner = (L.get("partner_id") or ["",""])[1]
            plan = (L.get("payment_plan_id") or ["",""])[1]
            for i, r in enumerate(lss, 1):
                w.writerow([lid, unit, partner, plan, i, r["name"], r["percentage"], r["date"],
                            r["amount"], (r.get("invoice_id") or ["",""])[1],
                            r.get("payment_state"), r.get("amount_residual")])
                n += 1
    print(f"wrote {path}  ({n} rows, {len(by_lead)} leads)")

    # groups
    def sig(lss): return tuple(round(r["percentage"], 2) for r in lss)
    groups = defaultdict(list)
    for lid, lss in by_lead.items():
        groups[sig(lss)].append(lid)
    gpath = os.path.join(OUT, "spa_groups.csv")
    rows = sorted(groups.items(), key=lambda kv: -len(kv[1]))
    with open(gpath, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["group","units","length","tail_pct","plans","sample_units","signature"])
        for i, (s, ids) in enumerate(rows, 1):
            plans = Counter((lead_by_id[x]["payment_plan_id"] or ["", "-"])[1] for x in ids).most_common(3)
            units = [(lead_by_id[x]["property_id"] or ["",""])[1] for x in ids][:5]
            w.writerow([i, len(ids), len(s), s[-1], "; ".join(f"{a}:{b}" for a,b in plans),
                        "; ".join(units), ",".join(f"{p:g}" for p in s[:6])])
    print(f"wrote {gpath}  ({len(rows)} groups)")


if __name__ == "__main__":
    main()
