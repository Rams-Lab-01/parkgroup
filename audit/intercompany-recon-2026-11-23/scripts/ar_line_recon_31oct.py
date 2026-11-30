"""Line-level AR reconciliation at 31 Oct 2026 and retag simulation."""
from __future__ import annotations

import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

import pandas as pd

sys.path.insert(0, r"C:\Parkgroup Data\odoo_mcp")
from pgre_client import OdooClient  # noqa: E402

EV = Path(__file__).resolve().parent.parent / "evidence"
CUT = "2026-10-31"
CFG = json.loads(Path(r"C:\Users\USER\.config\gencode\opencode.json").read_text(encoding="utf-8"))["mcp"]["odoo"]["environment"]

for line in Path(r"C:\Parkgroup Data\odoo_mcp\.env").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def client(which: str) -> OdooClient:
    if which == "pgre":
        return OdooClient(timeout=180)
    return OdooClient(url=CFG["ODOO_URL"], db="sgc_mt_parkgroup", login=CFG["ODOO_USER"],
                      key=CFG["ODOO_API_KEY"], timeout=180, transport="jsonrpc")


def canon_company(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "").upper().replace(" I N V ", " INV ")).strip()


def norm_move(s: str) -> str:
    return re.sub(r"\s*\[[A-Z0-9]+\]$", "", str(s).strip()).upper()


def norm_name(s: str) -> str:
    s = str(s or "").upper().replace("&", " AND ")
    s = re.sub(r"\[SUPERSEDED[^\]]*\]", " ", s)
    s = re.sub(r"[.,'\"()\\/]", " ", s)
    s = re.sub(r"\bI N V\b", "INV", s)
    s = re.sub(r"\bL L C\b", "LLC", s)
    return re.sub(r"\s+", " ", s).strip()


def fetch(which: str) -> pd.DataFrame:
    c = client(which)
    accs = c.execute_kw("account.account", "search_read", [[]], {"fields": ["id", "account_type"], "limit": 10000})
    ids = [a["id"] for a in accs if a["account_type"] == "asset_receivable"]
    dom = [["parent_state", "=", "posted"], ["account_id", "in", ids], ["date", "<=", CUT]]
    rows = c.execute_kw("account.move.line", "search_read", [dom], {
        "fields": ["id", "move_id", "date", "name", "partner_id", "debit", "credit", "balance", "company_id", "journal_id"],
        "limit": 100000, "order": "date, id"})
    return pd.DataFrame([{
        "id": r["id"], "move": r["move_id"][1] if r["move_id"] else "",
        "move_norm": norm_move(r["move_id"][1] if r["move_id"] else ""),
        "date": r["date"], "label": (r["name"] or "")[:90],
        "partner_id": r["partner_id"][0] if r["partner_id"] else None,
        "partner": r["partner_id"][1] if r["partner_id"] else "",
        "company_id": r["company_id"][0], "company": canon_company(r["company_id"][1]),
        "journal": r["journal_id"][1] if r["journal_id"] else "",
        "debit": r["debit"], "credit": r["credit"], "balance": round(r["balance"], 2),
    } for r in rows])


def match_lines(pg: pd.DataFrame, sg: pd.DataFrame):
    buckets = defaultdict(list)
    for i, r in pg.iterrows():
        buckets[(r["company"], r["move_norm"], r["date"], round(r["balance"], 2))].append(i)
    pairs, used = [], set()
    unmatched_sg = []
    for j, r in sg.iterrows():
        key = (r["company"], r["move_norm"], r["date"], round(r["balance"], 2))
        if buckets.get(key):
            i = buckets[key].pop()
            used.add(i)
            pairs.append((i, j))
        else:
            unmatched_sg.append(j)
    unmatched_pg = [i for i in pg.index if i not in used]
    return pairs, unmatched_pg, unmatched_sg


def main() -> None:
    pg = fetch("pgre")
    sg = fetch("sgc")
    pg.to_csv(EV / "ar_lines_pgre_31oct.csv", index=False)
    sg.to_csv(EV / "ar_lines_sgc_31oct.csv", index=False)

    pairs, only_pg, only_sg = match_lines(pg, sg)
    print(f"AR lines at {CUT}: pgre {len(pg)} ({pg.balance.sum():,.2f}) | sgc {len(sg)} ({sg.balance.sum():,.2f})")
    print(f"matched {len(pairs)} | only pgre {len(only_pg)} ({pg.loc[only_pg,'balance'].sum():,.2f}) | only sgc {len(only_sg)} ({sg.loc[only_sg,'balance'].sum():,.2f})")

    rows = []
    for i, j in pairs:
        p, s = pg.loc[i], sg.loc[j]
        np_, ns = norm_name(p["partner"]), norm_name(s["partner"])
        if np_ == ns:
            status = "OK"
        elif not ns:
            status = "RETAG_BLANK"
        elif not np_:
            status = "SGC_HAS_PARTNER_PGRE_BLANK"
        else:
            status = "PARTNER_DIFF"
        rows.append({
            "status": status, "company": p["company"], "company_id": p["company_id"],
            "move": p["move"], "date": p["date"], "balance": p["balance"],
            "pgre_id": p["id"], "sgc_id": s["id"], "pgre_partner": p["partner"], "sgc_partner": s["partner"],
            "pgre_partner_id": p["partner_id"], "sgc_partner_id": s["partner_id"],
            "label": p["label"],
        })
    matched = pd.DataFrame(rows)
    matched.to_csv(EV / "ar_line_match_31oct.csv", index=False)
    print("\nmatch status:")
    print(matched.groupby("status").agg(lines=("move", "count"), value=("balance", "sum")).round(2).to_string())

    retag = matched[matched["status"].isin(["RETAG_BLANK", "PARTNER_DIFF"])].copy()
    retag.to_csv(EV / "ar_retag_register_31oct.csv", index=False)
    print("\nretag / partner correction candidates:")
    print(retag.groupby(["status", "pgre_partner"]).agg(lines=("move", "count"), value=("balance", "sum")).round(2).sort_values("value").head(30).to_string())

    print("\nonly SGC (extra / duplicate):", len(only_sg), round(sg.loc[only_sg, "balance"].sum(), 2))
    print("only PGRE (missing):", len(only_pg), round(pg.loc[only_pg, "balance"].sum(), 2))
    sg.loc[only_sg].to_csv(EV / "ar_only_sgc_31oct.csv", index=False)
    pg.loc[only_pg].to_csv(EV / "ar_only_pgre_31oct.csv", index=False)


if __name__ == "__main__":
    main()
