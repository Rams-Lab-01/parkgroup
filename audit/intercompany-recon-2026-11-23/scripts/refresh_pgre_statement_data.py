"""Build current PGRE customer statement source data without changing the ledger."""
from __future__ import annotations

import csv
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from clients import pgre

ROOT = Path(__file__).resolve().parent.parent
EV = ROOT / "evidence"
CUT = "2026-11-24"
CUT_TS = pd.Timestamp(CUT)
TAG = "24nov2026"
UNIT_BY_COMPANY = {
    "AIWA REAL ESTATE DEVELOPMENT LLC": "AIWA",
    "PARK GROUP INVESTMENT LLC": "PGI",
    "PARK HOMES INTERNATIONAL REAL ESTATE LLC": "PHI",
    "PARK I N V PROPERTIES LLC": "PINV",
    "PARK INV PROPERTIES LLC": "PINV",
    "PARK REAL ESTATE DEVELOPMENT LLC OPC": "PRED",
    "PARK RESIDENCY REAL ESTATE DEVELOPMENT LLC": "PRES",
    "PBR REAL ESTATE DEVELOPMENT LLC OPC": "PBR",
}
DEVELOPER_IDS = {210}
GROUP_NAMES = {
    "AIWA REAL ESTATE DEVELOPMENT LLC",
    "PARK GROUP INVESTMENT LLC",
    "PARK HOMES INTERNATIONAL REAL ESTATE LLC",
    "PARK I N V PROPERTIES LLC",
    "PARK INV PROPERTIES LLC",
    "PARK REAL ESTATE DEVELOPMENT LLC OPC",
    "PARK RESIDENCY REAL ESTATE DEVELOPMENT LLC",
    "PBR REAL ESTATE DEVELOPMENT LLC OPC",
}


def chunks(seq, size=500):
    for i in range(0, len(seq), size):
        yield seq[i:i + size]


def main():
    c = pgre()
    domain = [
        ["parent_state", "=", "posted"],
        ["account_id.account_type", "=", "asset_receivable"],
        ["date", "<=", CUT],
    ]
    lines = c.execute_kw(
        "account.move.line", "search_read", [domain],
        {"fields": ["id", "move_id", "date", "partner_id", "company_id", "debit", "credit",
                    "balance", "amount_residual", "date_maturity", "name"],
         "limit": 100000, "order": "company_id, partner_id, date, id"},
    )
    move_ids = sorted({r["move_id"][0] for r in lines if r["move_id"]})
    partner_ids = sorted({r["partner_id"][0] for r in lines if r["partner_id"]})
    moves = {}
    for part in chunks(move_ids):
        for m in c.execute_kw("account.move", "read", [part],
                              {"fields": ["id", "name", "move_type", "invoice_date",
                                          "invoice_date_due", "payment_state"]}):
            moves[m["id"]] = m
    partners = {}
    for part in chunks(partner_ids):
        for p in c.execute_kw("res.partner", "read", [part],
                              {"fields": ["id", "name", "email", "phone", "is_company"]}):
            partners[p["id"]] = p

    rows = []
    for r in lines:
        mid = r["move_id"][0] if r["move_id"] else None
        m = moves.get(mid, {})
        pid = r["partner_id"][0] if r["partner_id"] else None
        p = partners.get(pid, {})
        rows.append({
            "id": r["id"],
            "move_id": str(r["move_id"]) if r["move_id"] else "False",
            "date": r["date"] or "",
            "partner_id": str(r["partner_id"]) if r["partner_id"] else "False",
            "company_id": str(r["company_id"]) if r["company_id"] else "False",
            "debit": round(r["debit"] or 0, 2),
            "credit": round(r["credit"] or 0, 2),
            "balance": round(r["balance"] or 0, 2),
            "amount_residual": round(r["amount_residual"] or 0, 2),
            "date_maturity": r["date_maturity"] or "False",
            "name": (r["name"] or "").strip(),
            "move_id_num": mid or 0,
            "partner_id_num": pid,
            "partner": r["partner_id"][1] if r["partner_id"] else "",
            "company": r["company_id"][1] if r["company_id"] else "",
            "move": m.get("name") or "",
            "move_type": m.get("move_type") or "",
            "invoice_date": m.get("invoice_date") or "False",
            "due_date": m.get("invoice_date_due") or "False",
            "payment_state": m.get("payment_state") or "",
            "email": p.get("email") or "False",
            "phone": p.get("phone") or "False",
            "is_company": bool(p.get("is_company")),
        })
    rows.sort(key=lambda x: (x["company"], x["partner"] or "", x["date"], x["id"]))
    out = EV / f"pgre_open_items_{TAG}.csv"
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print("open items", len(rows), "balance", round(sum(x["balance"] for x in rows), 2), "->", out)

    d = pd.DataFrame(rows)
    d["date_maturity"] = pd.to_datetime(d["date_maturity"], errors="coerce")
    d["due_date"] = pd.to_datetime(d["due_date"], errors="coerce")
    d["due_use"] = d["date_maturity"].fillna(d["due_date"]).fillna(CUT_TS)
    d["res"] = pd.to_numeric(d["amount_residual"], errors="coerce").fillna(0).round(2)
    d["balance"] = pd.to_numeric(d["balance"], errors="coerce").fillna(0).round(2)
    d["is_overdue"] = (d["res"] > 0.004) & (d["due_use"] <= CUT_TS)
    d["is_future"] = (d["res"] > 0.004) & (d["due_use"] > CUT_TS)
    d["is_credit"] = d["res"] < -0.004
    d["overdue_amt"] = d["res"].where(d["is_overdue"], 0)
    d["future_amt"] = d["res"].where(d["is_future"], 0)
    d["credit_amt"] = d["res"].where(d["is_credit"], 0)
    agg = d.groupby(["company", "partner_id_num"], dropna=False).agg(
        balance=("balance", "sum"), open=("res", "sum"),
        overdue=("overdue_amt", "sum"), future=("future_amt", "sum"),
        credit=("credit_amt", "sum"), lines=("id", "count"),
        email=("email", "first"), phone=("phone", "first"),
        partner=("partner", "first"), unit=("company", "first"),
    ).reset_index()
    agg["balance"] = agg["balance"].round(2)
    agg["open"] = agg["open"].round(2)
    agg["overdue"] = agg["overdue"].round(2)
    agg["future"] = agg["future"].round(2)
    agg["credit"] = agg["credit"].round(2)
    agg["check"] = (agg["balance"] - (agg["overdue"] + agg["future"] + agg["credit"])).round(2)
    agg["unit"] = agg["unit"].map(UNIT_BY_COMPANY).fillna("")

    old = pd.read_csv(EV / "pgre_customer_followup_list_31oct.csv")
    old["partner_id_num"] = old["partner_id_num"].fillna(-1).astype(int)
    old_map = {(r.company, int(r.partner_id_num)): r for r in old.itertuples()}
    known = set(old_map)
    out_rows = []
    for x in agg.itertuples():
        key = (x.company, int(x.partner_id_num) if pd.notna(x.partner_id_num) else -1)
        o = old_map.get(key)
        if o is not None:
            typ = o.type
            unit = o.unit if isinstance(o.unit, str) and o.unit else x.unit
        else:
            name_u = str(x.partner or "").upper()
            pid_num = int(x.partner_id_num) if pd.notna(x.partner_id_num) else -1
            if pid_num in DEVELOPER_IDS:
                typ = "Developer partner"
            elif "STAFF" in name_u or "PRO STAFF" in name_u:
                typ = "Staff"
            elif name_u in GROUP_NAMES:
                typ = "Intercompany"
            elif "SHINE SQUARE" in name_u:
                typ = "Contractor"
            else:
                typ = "Customer"
            unit = x.unit
        followup = typ == "Customer" and x.balance > 0.004 and x.overdue > 0.004
        out_rows.append({
            "company": x.company, "partner_id_num": int(x.partner_id_num) if pd.notna(x.partner_id_num) else -1,
            "partner": x.partner, "balance": x.balance, "open": x.open, "overdue": x.overdue,
            "future": x.future, "credit": x.credit, "email": x.email, "lines": x.lines,
            "check": x.check, "unit": unit, "type": typ, "followup": followup,
            "phone": x.phone,
        })
    f = pd.DataFrame(out_rows)
    f.loc[f["partner_id_num"].isin(DEVELOPER_IDS), "type"] = "Developer partner"
    f.loc[f["partner_id_num"].isin(DEVELOPER_IDS), "followup"] = False
    f = f.sort_values(["followup", "balance"], ascending=[False, False])
    fout = EV / f"pgre_customer_followup_list_{TAG}.csv"
    f.to_csv(fout, index=False)
    print("followup", len(f), "true", int(f.followup.sum()), "->", fout)
    print("customer balance", round(f[f.type == "Customer"].balance.sum(), 2),
          "overdue", round(f[f.type == "Customer"].overdue.sum(), 2),
          "credits", round(f[f.type == "Customer"].credit.sum(), 2))
    print("developer", f[f.type == "Developer partner"][["partner", "balance", "overdue", "credit"]].to_string(index=False))


if __name__ == "__main__":
    main()
