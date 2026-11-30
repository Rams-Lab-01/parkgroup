"""One-to-one mapped AR balance correction register at 31 Oct 2026.

Each SGC customer record maps to at most one PGRE customer record:
  1. exact folded name in the same company;
  2. PGRE name contained in the SGC name (joint buyer / spelling variant),
     chosen longest first and not already used;
  3. otherwise target zero.
PGRE records not mapped to any SGC record get a new partner and a JV.
Excess unallocated SGC AR is reclassified to the migration account.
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

    pt = pg[pg.partner != ""].groupby(["co", "partner"]).balance.sum().reset_index()
    st = sg[sg.partner != ""].groupby(["co", "partner"]).balance.sum().reset_index()
    pt["f"] = pt.partner.map(fold)
    st["f"] = st.partner.map(fold)

    c = OdooClient(url=CFG["ODOO_URL"], db="sgc_mt_parkgroup", login=CFG["ODOO_USER"],
                   key=CFG["ODOO_API_KEY"], timeout=120, transport="jsonrpc")
    partners = c.execute_kw("res.partner", "search_read", [[]], {"fields": ["id", "name", "active"], "limit": 30000})
    pid_by_fold = {}
    for p in partners:
        k = fold(p["name"])
        if k and (k not in pid_by_fold or (p["active"] and not pid_by_fold[k]["active"])):
            pid_by_fold[k] = p

    # map each SGC record to one PGRE record (same company)
    used = set()
    maps = {}
    for _, s in st.sort_values("balance", key=lambda x: x.abs(), ascending=False).iterrows():
        cands = pt[(pt.co == s.co)]
        exact = cands[cands.f == s.f]
        pick = None
        if not exact.empty:
            pick = exact.iloc[0]
        else:
            # name containment: PGRE folded name inside SGC folded name
            sub = cands[cands.apply(lambda r: bool(r["f"]) and r["f"] in s.f and len(r["f"]) >= 8, axis=1)]
            sub = sub[~sub.partner.isin(used)]
            if not sub.empty:
                pick = sub.sort_values("f", key=lambda x: x.str.len(), ascending=False).iloc[0]
        if pick is not None and pick["partner"] not in used:
            used.add(pick["partner"])
            maps[(s.co, s.partner)] = pick["partner"]
        else:
            maps[(s.co, s.partner)] = None

    st["target_pgre"] = [maps.get((r.co, r.partner)) for _, r in st.iterrows()]
    st = st.merge(pt[["co", "partner", "balance"]].rename(columns={"partner": "target_pgre", "balance": "pgre"}),
                  on=["co", "target_pgre"], how="left")
    st["pgre"] = st["pgre"].fillna(0)
    st["adj"] = (st.pgre - st.balance).round(2)

    rows = []
    create = {}
    for _, r in st.iterrows():
        hit = pid_by_fold.get(fold(r.partner))
        if hit:
            rows.append({
                "company": r.co, "partner_name": hit["name"], "partner_id": hit["id"],
                "pgre_name": r.target_pgre or "", "pgre_balance": round(r.pgre, 2),
                "sgc_balance": round(r.balance, 2), "adjustment": round(r.adj, 2),
                "scenario": "JV",
            })
        else:
            nm = r.partner
            create.setdefault(fold(nm), {"name": nm, "pgre": 0.0, "sgc": 0.0, "companies": set()})
            create[fold(nm)]["pgre"] += r.pgre
            create[fold(nm)]["sgc"] += r.balance
            create[fold(nm)]["companies"].add(r.co)
            rows.append({
                "company": r.co, "partner_name": nm, "partner_id": None,
                "pgre_name": r.target_pgre or "", "pgre_balance": round(r.pgre, 2),
                "sgc_balance": round(r.balance, 2), "adjustment": round(r.adj, 2),
                "scenario": "CREATE_PARTNER_JV",
            })

    # PGRE records never mapped: create a partner for the balance
    unmapped = pt[~pt.partner.isin(used)]
    for _, r in unmapped.iterrows():
        if abs(r.balance) < 0.005:
            continue
        key = (r.co, r.partner)
        nm = r.partner
        create.setdefault(fold(nm), {"name": nm, "pgre": 0.0, "sgc": 0.0, "companies": set()})
        create[fold(nm)]["pgre"] += r.balance
        create[fold(nm)]["companies"].add(r.co)
        rows.append({
            "company": r.co, "partner_name": nm, "partner_id": None,
            "pgre_name": nm, "pgre_balance": round(r.balance, 2),
            "sgc_balance": 0.0, "adjustment": round(r.balance, 2),
            "scenario": "CREATE_PARTNER_JV",
        })

    reg = pd.DataFrame(rows)
    reg = reg[reg.adjustment.abs() > 0.004].sort_values(["company", "adjustment"], key=lambda s: s.abs() if s.name == "adjustment" else s)
    reg.to_csv(EV / "ar_fix_mapped_register.csv", index=False)

    print("register rows", len(reg), "| pgre", round(reg.pgre_balance.sum(), 2), "| sgc", round(reg.sgc_balance.sum(), 2), "| adj", round(reg.adjustment.sum(), 2))
    print("PGRE total", round(pt.balance.sum(), 2), "| SGC total", round(st.balance.sum(), 2), "| diff", round(pt.balance.sum() - st.balance.sum(), 2))
    print("JV", (reg.scenario == "JV").sum(), round(reg[reg.scenario == "JV"].adjustment.sum(), 2),
          "| CREATE", (reg.scenario == "CREATE_PARTNER_JV").sum(), round(reg[reg.scenario == "CREATE_PARTNER_JV"].adjustment.sum(), 2))
    print("\ntop 25:")
    print(reg.reindex(reg.adjustment.abs().sort_values(ascending=False).index).head(25)[
        ["company", "partner_name", "partner_id", "pgre_balance", "sgc_balance", "adjustment", "scenario"]
    ].to_string(index=False))
    print("\npartners to create:")
    for k, v in create.items():
        print(f"  {v['name'][:60]:62s} pgre={v['pgre']:>12,.2f} sgc={v['sgc']:>12,.2f}")

    pu = pg[pg.partner == ""].groupby("co").balance.sum().rename("pgre_unalloc")
    su = sg[sg.partner == ""].groupby("co").balance.sum().rename("sgc_unalloc")
    u = pd.concat([pu, su], axis=1).fillna(0)
    u["reclass"] = (u.pgre_unalloc - u.sgc_unalloc).round(2)
    u.to_csv(EV / "ar_fix_mapped_unalloc.csv")
    print("\nunallocated reclass", round(u.reclass.sum(), 2), "| net check", round(reg.adjustment.sum() + u.reclass.sum(), 2))


if __name__ == "__main__":
    main()
