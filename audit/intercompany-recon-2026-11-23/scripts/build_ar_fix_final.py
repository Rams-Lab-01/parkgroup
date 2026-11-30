"""Final AR correction register at 31 Oct 2026 (company + folded-name targets).

PGRE targets are grouped by company and folded customer name, summing duplicate
partner records. Each SGC customer record maps to at most one target; the largest
record wins, others are set to zero. Unmapped PGRE targets get a new partner.
"""
from __future__ import annotations

import json
import re
import sys
import unicodedata
from pathlib import Path

import pandas as pd

sys.path.insert(0, r"C:\Parkgroup Data\odoo_mcp")
from pgre_client import OdooClient  # noqa: E402

EV = Path(__file__).resolve().parent.parent / "evidence"
CFG = json.loads(Path(r"C:\Users\USER\.config\gencode\opencode.json").read_text(encoding="utf-8"))["mcp"]["odoo"]["environment"]


def fold(s):
    s = unicodedata.normalize("NFKD", str(s or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.upper().replace("&", " AND ")
    s = re.sub(r"\[SUPERSEDED[^\]]*\]", " ", s)
    s = re.sub(r"[^A-Z0-9 ]", " ", s)
    s = re.sub(r"\bI N V\b", "INV", s)
    s = re.sub(r"\bL L C\b", "LLC", s)
    return re.sub(r"\s+", " ", s).strip()


def co(s):
    return re.sub(r"\s+", " ", str(s or "").upper().replace(" I N V ", " INV ")).strip()


def main():
    pg = pd.read_csv(EV / "ar_lines_pgre_31oct.csv")
    sg = pd.read_csv(EV / "ar_lines_sgc_31oct.csv")
    pg["partner"] = pg.partner.fillna("")
    sg["partner"] = sg.partner.fillna("")
    pg["co"] = pg.company.map(co)
    sg["co"] = sg.company.map(co)

    # PGRE target per company + folded name (sum duplicate partner records)
    pt = pg[pg.partner != ""].copy()
    pt["f"] = pt.partner.map(fold)
    target = pt.groupby(["co", "f"]).agg(pgre_name=("partner", "first"), pgre=("balance", "sum")).reset_index()

    # SGC records individually
    st = sg[sg.partner != ""].groupby(["co", "partner"]).balance.sum().reset_index()
    st["f"] = st.partner.map(fold)

    used = set()
    mapping = {}
    for _, s in st.sort_values("balance", key=lambda x: x.abs(), ascending=False).iterrows():
        cand = target[target.co == s.co]
        pick = cand[cand.f == s.f]
        if pick.empty:
            sub = cand[cand.apply(lambda r: bool(r.f) and r.f in s.f and len(r.f) >= 8, axis=1)]
            if not sub.empty:
                sub = sub[~sub.apply(lambda r: (r["co"], r["f"]) in used, axis=1)]
            if sub.empty:
                pick = sub
            else:
                pick = sub.assign(_len=sub["f"].str.len()).sort_values("_len", ascending=False).head(1)
        if not pick.empty and (pick.iloc[0]["co"], pick.iloc[0]["f"]) not in used:
            f = pick.iloc[0]["f"]
            used.add((s.co, f))
            mapping[(s.co, s.partner)] = f
        else:
            mapping[(s.co, s.partner)] = None

    st["target_f"] = st.apply(lambda r: mapping.get((r.co, r.partner)), axis=1)
    st = st.merge(target.rename(columns={"f": "target_f"}), on=["co", "target_f"], how="left")
    st["pgre"] = st["pgre"].fillna(0)
    st["adj"] = (st.pgre - st.balance).round(2)

    c = OdooClient(url=CFG["ODOO_URL"], db="sgc_mt_parkgroup", login=CFG["ODOO_USER"],
                   key=CFG["ODOO_API_KEY"], timeout=120, transport="jsonrpc")
    partners = c.execute_kw("res.partner", "search_read", [[]], {"fields": ["id", "name", "active"], "limit": 30000})
    pid_by_fold = {}
    for p in partners:
        k = fold(p["name"])
        if k and (k not in pid_by_fold or (p["active"] and not pid_by_fold[k]["active"])):
            pid_by_fold[k] = p

    rows = []
    for _, r in st.iterrows():
        if abs(r["adj"]) < 0.005:
            continue
        hit = pid_by_fold.get(fold(r.partner))
        rows.append({
            "company": r.co, "partner_name": hit["name"] if hit else r.partner,
            "partner_id": hit["id"] if hit else None,
            "pgre_name": r.pgre_name if isinstance(r.pgre_name, str) else "",
            "pgre_balance": round(r.pgre, 2), "sgc_balance": round(r.balance, 2),
            "adjustment": round(r.adj, 2),
            "scenario": "JV" if hit else "CREATE_PARTNER_JV",
        })

    # PGRE targets never used -> create partner
    for _, t in target[~target.f.isin(used)].iterrows():
        if abs(t.pgre) < 0.005:
            continue
        hit = pid_by_fold.get(t.f)
        rows.append({
            "company": t.co, "partner_name": hit["name"] if hit else t.pgre_name,
            "partner_id": hit["id"] if hit else None,
            "pgre_name": t.pgre_name, "pgre_balance": round(t.pgre, 2),
            "sgc_balance": 0.0, "adjustment": round(t.pgre, 2),
            "scenario": "JV" if hit else "CREATE_PARTNER_JV",
        })

    reg = pd.DataFrame(rows)
    reg = reg[reg.adjustment.abs() > 0.004].sort_values(["company", "adjustment"], key=lambda s: s.abs() if s.name == "adjustment" else s)
    reg.to_csv(EV / "ar_fix_final_register.csv", index=False)

    pu = pg[pg.partner == ""].groupby("co").balance.sum().rename("pgre_unalloc")
    su = sg[sg.partner == ""].groupby("co").balance.sum().rename("sgc_unalloc")
    u = pd.concat([pu, su], axis=1).fillna(0)
    u["reclass"] = (u.pgre_unalloc - u.sgc_unalloc).round(2)
    u.to_csv(EV / "ar_fix_final_unalloc.csv")

    print("register rows", len(reg), "| pgre", round(reg.pgre_balance.sum(), 2), "| sgc", round(reg.sgc_balance.sum(), 2), "| adj", round(reg.adjustment.sum(), 2))
    print("PGRE total", round(target.pgre.sum(), 2), "| SGC total", round(st.balance.sum(), 2), "| diff", round(target.pgre.sum() - st.balance.sum(), 2))
    print("JV", (reg.scenario == "JV").sum(), round(reg[reg.scenario == "JV"].adjustment.sum(), 2),
          "| CREATE", (reg.scenario == "CREATE_PARTNER_JV").sum(), round(reg[reg.scenario == "CREATE_PARTNER_JV"].adjustment.sum(), 2))
    print("\ntop 25:")
    print(reg.reindex(reg.adjustment.abs().sort_values(ascending=False).index).head(25)[
        ["company", "partner_name", "partner_id", "pgre_balance", "sgc_balance", "adjustment", "scenario"]
    ].to_string(index=False))
    print("\npartners to create:")
    for _, r in reg[reg.scenario == "CREATE_PARTNER_JV"].iterrows():
        print(f"  {r['partner_name'][:58]:60s} {r['company'][:40]:42s} {r['adjustment']:>14,.2f}")
    print("\nunallocated reclass", round(u.reclass.sum(), 2), "| net check", round(reg.adjustment.sum() + u.reclass.sum(), 2))


if __name__ == "__main__":
    main()
