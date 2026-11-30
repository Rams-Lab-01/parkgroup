"""Build a bulk payload for one schedule group from production (read-only).

Outputs JSON: list of contracts with
  unit, buyer, project (mapped from production company), spa lines, recon groups.
Recon group key = "payment_date|total"; value = {normalized_invoice_name: amount}.
"""
from __future__ import annotations
import csv, json, re, sys
from collections import defaultdict
sys.path.insert(0, r"C:\Parkgroup Data\odoo_mcp")
from dotenv import load_dotenv  # noqa: E402
load_dotenv(r"C:\Parkgroup Data\odoo_mcp\.env")
from pgre_client import OdooClient  # noqa: E402

norm = lambda s: re.sub(r"\s*\[[^\]]+\]\s*", "", s or "").strip()
CSV = r"C:\Parkgroup Data\odoo_mcp\data\spa_schedule.csv"
COMPANY2PROJECT = {
    "PARK REAL ESTATE DEVELOPMENT LLC OPC": "PARK Beach Residence I",
    "PBR REAL ESTATE DEVELOPMENT LLC OPC": "PARK Beach Residence II",
    "PARK RESIDENCY REAL ESTATE DEVELOPMENT LLC": "PARK Residency",
    "AIWA REAL ESTATE DEVELOPMENT LLC": "PARK Golf Views",
}


def load_schedule():
    by_lead = defaultdict(list)
    meta = {}
    for r in csv.DictReader(open(CSV, encoding="utf-8")):
        lid = int(r["lead_id"])
        by_lead[lid].append(r)
        meta[lid] = {"unit": r["unit"], "buyer": r["partner"], "plan": r["plan"]}
    for k in by_lead:
        by_lead[k].sort(key=lambda x: int(x["sn"]))
    return by_lead, meta


def group_index(by_lead):
    def sig(lss):
        return tuple(round(float(x["percentage"]), 2) for x in lss)
    g = defaultdict(list)
    for lid, lss in by_lead.items():
        g[sig(lss)].append(lid)
    return sorted(g.values(), key=len, reverse=True)


def main():
    arg = sys.argv[1] if len(sys.argv) > 1 else "1"
    c = OdooClient()
    by_lead, meta = load_schedule()
    groups = group_index(by_lead)
    if arg == "all":
        lead_ids = list(by_lead.keys())
        out_idx = 0
        print(f"ALL leads: {len(lead_ids)} units")
    elif arg == "rest":
        lead_ids = [l for g in groups[2:] for l in g]
        out_idx = 99
        print(f"REST (groups 3+): {len(lead_ids)} units")
    else:
        gidx = int(arg)
        lead_ids = groups[gidx - 1]
        out_idx = gidx
        print(f"group {gidx}: {len(lead_ids)} units")

    leads = c.read("crm.lead", lead_ids, ["id", "name", "company_id", "partner_id", "property_id"])
    payload = []
    for L in leads:
        lid = L["id"]
        unit = meta[lid]["unit"].strip("[] ").split("]")[-1].strip() if meta[lid]["unit"] else L["name"]
        unit = re.sub(r"^\[|\].*$", "", unit).strip() or L["name"]
        buyer = (L.get("partner_id") or ["", ""])[1]
        company = (L.get("company_id") or ["", ""])[1]
        project = COMPANY2PROJECT.get(company, company)
        prop = L.get("property_id") or [None, None]
        spa = [(int(r["sn"]), r["name"], round(float(r["percentage"]), 6), r["due_date"], round(float(r["amount"]), 2))
               for r in by_lead[lid]]
        # invoices for this lead
        dom = [("move_type", "=", "out_invoice"), ("partner_id", "=", (L.get("partner_id") or [0])[0])]
        if prop[0]:
            dom.append(("property_id", "=", prop[0]))
        invs = c.search_read("account.move", dom, ["id", "name"], limit=0)
        invnames = {m["id"]: norm(m["name"]) for m in invs}
        recon = {}
        if invnames:
            ml = c.search_read("account.move.line",
                               [("move_id", "in", list(invnames)), ("account_id.account_type", "=", "asset_receivable")],
                               ["id", "move_id"], limit=0)
            l2i = {r["id"]: invnames[r["move_id"][0]] for r in ml}
            pr = c.search_read("account.partial.reconcile", [("debit_move_id", "in", list(l2i))],
                               ["amount", "debit_move_id", "credit_move_id"], limit=0)
            clids = sorted({r["credit_move_id"][0] for r in pr})
            if clids:
                cl = c.read("account.move.line", clids, ["move_id"])
                cl2m = {r["id"]: r["move_id"][0] for r in cl}
                mdates = {m["id"]: m["date"] for m in c.read("account.move", sorted(set(cl2m.values())), ["date"])}
                tmp = {}
                for r in pr:
                    clid = r["credit_move_id"][0]
                    d = mdates.get(cl2m.get(clid))
                    g = tmp.setdefault(clid, {"date": d, "total": 0.0, "invs": {}})
                    g["total"] = round(g["total"] + r["amount"], 2)
                    g["invs"][l2i[r["debit_move_id"][0]]] = round(g["invs"].get(l2i[r["debit_move_id"][0]], 0.0) + r["amount"], 2)
                for clid, g in tmp.items():
                    recon[f"{g['date']}|{round(g['total'],2)}"] = g["invs"]
        payload.append({"unit": unit, "buyer": buyer, "project": project,
                        "spa": spa, "recon": recon})
    pass  # out_idx set above
    out = r"C:\Users\USER\AppData\Local\Temp\opencode\group_%d.json" % out_idx
    json.dump(payload, open(out, "w", encoding="utf-8"))
    nspa = sum(len(p["spa"]) for p in payload)
    nrec = sum(len(p["recon"]) for p in payload)
    print(f"wrote {out}: contracts={len(payload)} spa_lines={nspa} recon_groups={nrec}")
    for p in payload[:2]:
        print("  ", p["project"], p["unit"], p["buyer"], "spa=", len(p["spa"]), "recon=", len(p["recon"]))


if __name__ == "__main__":
    main()

