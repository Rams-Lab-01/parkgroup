"""Apply the 31 Oct 2026 AR balance correction to sgc_mt_parkgroup.

Default is a dry run. Use --apply to create and post the JVs.

The pack:
  * sets every SGC customer AR balance to the PGRE balance of the same name
    at 31 Oct (or zero where PGRE has no such name);
  * reclassifies the excess unallocated AR to a migration account;
  * leaves a net clearing balance of 174,136.21, the total AR difference.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

import pandas as pd

sys.path.insert(0, r"C:\Parkgroup Data\odoo_mcp")
from pgre_client import OdooClient  # noqa: E402

EV = Path(__file__).resolve().parent.parent / "evidence"
CFG = json.loads(Path(r"C:\Users\USER\.config\gencode\opencode.json").read_text(encoding="utf-8"))["mcp"]["odoo"]["environment"]
CUT = "2026-10-31"
REF = "AR-MIG-2026-10-31"
ACC_CODE = "190999"
ACC_NAME = "Migration AR Reconciliation"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    reg = pd.read_csv(EV / "ar_fix_final_aggregated.csv")
    un = pd.read_csv(EV / "ar_fix_exact_unalloc.csv")

    c = OdooClient(url=CFG["ODOO_URL"], db="sgc_mt_parkgroup", login=CFG["ODOO_USER"],
                   key=CFG["ODOO_API_KEY"], timeout=180, transport="jsonrpc")
    companies = {x["name"]: x["id"] for x in c.search_read("res.company", [], ["id", "name"])}
    journals = {}
    for j in c.search_read("account.journal", [["type", "=", "general"], ["code", "=", "JV"]], ["id", "code", "company_id"]):
        journals[j["company_id"][0]] = j["id"]
    print("companies", len(companies), "| MISC journals", len(journals))

    accs = c.execute_kw("account.account", "search_read", [[]], {"fields": ["id", "account_type"], "limit": 20000})
    ar_ids = [a["id"] for a in accs if a["account_type"] == "asset_receivable"]
    rows = c.execute_kw("account.move.line", "read_group",
                        [[["parent_state", "=", "posted"], ["account_id", "in", ar_ids], ["date", "<=", CUT]],
                         ["company_id", "partner_id", "account_id", "balance:sum"], ["company_id", "partner_id", "account_id"]],
                        {"lazy": False, "limit": 5000})
    acc_by = {}
    for r in rows:
        key = (r["company_id"][0], r["partner_id"][0] if r["partner_id"] else None)
        if key not in acc_by or abs(r["balance"]) > abs(acc_by[key][1]):
            acc_by[key] = (r["account_id"][0], r["balance"])
    # company fallback: largest AR account
    fallback = {}
    for (cid, pid), (aid, bal) in acc_by.items():
        if cid not in fallback or abs(bal) > abs(fallback[cid][1]):
            fallback[cid] = (aid, bal)
    print("AR account map", len(acc_by), "| fallback", {k: v[0] for k, v in fallback.items()})

    # build JV lines per company
    plans = defaultdict(list)
    for _, r in reg.iterrows():
        cid = companies.get(r["company"])
        if cid is None:
            print("UNKNOWN COMPANY", r["company"]); continue
        pid = int(r["pid"]) if pd.notna(r["pid"]) else None
        if pid is None:
            if str(r["partner_name"]).strip() == "CAO Shahzad":
                pid = -1
            else:
                continue
        aid = acc_by.get((cid, pid), fallback.get(cid))[0] if acc_by.get((cid, pid), fallback.get(cid)) else None
        amt = round(float(r["adjustment"]), 2)
        plans[cid].append({"partner_id": pid, "account_id": aid, "debit": max(amt, 0), "credit": max(-amt, 0),
                           "name": f"AR correction 31 Oct 2026 - {r['partner_name']}"[:180]})
    for _, r in un.iterrows():
        cid = companies.get(r["co"])
        if cid is None:
            continue
        aid = fallback.get(cid)[0] if fallback.get(cid) else None
        amt = round(float(r["reclass"]), 2)
        plans[cid].append({"partner_id": None, "account_id": aid, "debit": max(amt, 0), "credit": max(-amt, 0),
                           "name": "Unallocated AR reclassification to migration account"})

    total_net = 0.0
    for cid, lines in plans.items():
        d = round(sum(x["debit"] for x in lines), 2)
        cr = round(sum(x["credit"] for x in lines), 2)
        net = round(d - cr, 2)
        total_net += net
        print(f"\ncompany {cid}: AR debit {d:,.2f} credit {cr:,.2f} net {net:,.2f} | clearing line {(-net):,.2f}")
        for x in lines[:4]:
            print("   ", x["name"][:70], "D", x["debit"], "C", x["credit"], "acc", x["account_id"], "partner", x["partner_id"])
    print("\nTOTAL AR net", round(total_net, 2), "(should be -174,136.21)")
    if not args.apply:
        print("\nDRY RUN. Re-run with --apply to write.")
        return

    # ---------------------------------------------------------------- apply
    acc_ids = {}
    existing = c.search_read("account.account", [["name", "=", ACC_NAME]], ["id", "company_ids", "code"])
    code_map = {67: "190999", 58: "190989", 64: "190988", 68: "190987", 65: "190986", 66: "190985", 1: "190984"}
    for a in existing:
        for cid in a["company_ids"]:
            acc_ids[cid] = a["id"]
    for cid in companies.values():
        if cid in acc_ids:
            print("using existing migration account", acc_ids[cid], "company", cid)
            continue
        code = code_map.get(cid, str(190900 + cid))
        acc_ids[cid] = c.execute_kw("account.account", "create", [{
            "code": code, "name": ACC_NAME, "account_type": "asset_current",
            "company_ids": [(6, 0, [cid])], "reconcile": False,
        }])
        print("created migration account", acc_ids[cid], "company", cid, "code", code)

    # CAO Shahzad if missing
    cao = c.search_read("res.partner", [["name", "=", "CAO Shahzad"]], ["id"])
    if cao:
        cao_id = cao[0]["id"]
    else:
        cao_id = c.execute_kw("res.partner", "create", [{"name": "CAO Shahzad", "customer_rank": 1}])
        print("created partner CAO Shahzad", cao_id)

    created = []
    for cid, lines in plans.items():
        payload = []
        for x in lines:
            pid = x["partner_id"]
            if pid is None and cid == companies.get("PARK GROUP INVESTMENT LLC") and x["debit"] == 0:
                pass
            payload.append((0, 0, {
                "account_id": x["account_id"], "partner_id": pid,
                "debit": x["debit"], "credit": x["credit"], "name": x["name"],
            }))
        # replace CAO placeholder
        for i, x in enumerate(lines):
            if x["partner_id"] == -1:
                payload[i][2]["partner_id"] = cao_id
        d = round(sum(x["debit"] for x in lines), 2)
        cr = round(sum(x["credit"] for x in lines), 2)
        net = round(d - cr, 2)
        payload.append((0, 0, {
            "account_id": acc_ids[cid], "partner_id": False,
            "debit": max(-net, 0), "credit": max(net, 0),
            "name": "Migration AR reconciliation 31 Oct 2026",
        }))
        move = c.execute_kw("account.move", "create", [{
            "move_type": "entry", "journal_id": journals[cid], "date": CUT, "ref": REF,
            "company_id": cid, "line_ids": payload,
        }])
        c.execute_kw("account.move", "action_post", [[move]])
        created.append((cid, move))
        print("posted JV", move, "company", cid)
    print("created", created)


if __name__ == "__main__":
    main()
