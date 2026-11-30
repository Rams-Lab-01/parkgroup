"""Export per-lead SPA binding total (all loan lines = installments + fees) and
the non-installment (fee/discount) breakdown. Read-only."""
import sys, csv, re
from collections import defaultdict
sys.path.insert(0, r"C:\Parkgroup Data\odoo_mcp")
from dotenv import load_dotenv  # noqa: E402
load_dotenv(r"C:\Parkgroup Data\odoo_mcp\.env")
from pgre_client import OdooClient  # noqa: E402

COMPANY2PROJECT = {
    "PARK REAL ESTATE DEVELOPMENT LLC OPC": "PARK Beach Residence I",
    "PBR REAL ESTATE DEVELOPMENT LLC OPC": "PARK Beach Residence II",
    "PARK RESIDENCY REAL ESTATE DEVELOPMENT LLC": "PARK Residency",
    "AIWA REAL ESTATE DEVELOPMENT LLC": "PARK Golf Views",
}

def main():
    c = OdooClient()
    leads = c.search_read("crm.lead", [("stage_id.name", "in", ["SPA", "Oqood"])],
                          ["id", "name", "company_id", "partner_id", "property_id"], limit=0)
    out = []
    for L in leads:
        lid = L["id"]
        fl = c.read("crm.lead", [lid], ["filtered_loan_line_ids"])[0]["filtered_loan_line_ids"] or []
        allids = [r["id"] for r in c.search_read("loan.line", [("lead_id", "=", lid)], ["id"], limit=0)]
        lines = c.read("loan.line", allids, ["name", "amount"]) if allids else []
        sched = sum(x["amount"] or 0 for x in lines if (x["name"] or "").lower().startswith("installment"))
        fees = [(x["name"], x["amount"]) for x in lines if not (x["name"] or "").lower().startswith("installment")]
        total = sum(x["amount"] or 0 for x in lines)
        unit = (L.get("property_id") or ["", ""])[1]
        unit = re.sub(r"^\[([^\]]+)\].*", r"\1", unit)
        out.append({
            "lead_id": lid, "unit": unit, "buyer": (L.get("partner_id") or ["", ""])[1],
            "project": COMPANY2PROJECT.get((L.get("company_id") or ["", ""])[1], ""),
            "schedule_sum": round(sched, 2), "binding_total": round(total, 2),
            "fees": "; ".join(f"{n}:{a:g}" for n, a in fees),
        })
    p = r"C:\Parkgroup Data\odoo_mcp\data\spa_binding.csv"
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)
    print(f"wrote {p}: {len(out)} leads")
    # how many have fees
    wf = [o for o in out if o["fees"]]
    print("leads with non-installment lines (fees/discount):", len(wf))
    for o in wf[:5]:
        print("  ", o["unit"], o["buyer"][:18], "sched=%.0f total=%.0f fees=[%s]" % (o["schedule_sum"], o["binding_total"], o["fees"]))

if __name__ == "__main__":
    main()
