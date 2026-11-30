"""Exact-name AR balance correction register at 31 Oct 2026.

Rule:
  * each SGC customer record is set to the PGRE balance of the same normalised
    name in the same company;
  * if PGRE has no such name, the SGC record is set to zero;
  * each PGRE name with no SGC record gets a new partner and a JV for the PGRE
    balance;
  * excess unallocated SGC AR is reclassified so unallocated AR equals PGRE.
No name-variant merging, so no double counting.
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

    # PGRE target by company + folded name
    pt = pg[pg.partner != ""].groupby(["co", "partner"]).balance.sum().reset_index()
    pt["key"] = pt.co + "|" + pt.partner.map(fold)
    pagg = pt.groupby("key").agg(co=("co", "first"), pgre_name=("partner", "first"), pgre=("balance", "sum"))

    # SGC current by company + folded name
    st = sg[sg.partner != ""].groupby(["co", "partner"]).balance.sum().reset_index()
    st["key"] = st.co + "|" + st.partner.map(fold)
    sagg = st.groupby("key").agg(sgc_name=("partner", "first"), sgc=("balance", "sum"))

    out = pagg.join(sagg, how="outer").reset_index()
    out["co"] = out["co"].fillna(out["key"].str.split("|").str[0])
    out["pgre"] = out["pgre"].fillna(0)
    out["sgc"] = out["sgc"].fillna(0)
    out["pgre_name"] = out["pgre_name"].fillna("")
    out["sgc_name"] = out["sgc_name"].fillna("")
    out["adj"] = (out["pgre"] - out["sgc"]).round(2)

    c = OdooClient(url=CFG["ODOO_URL"], db="sgc_mt_parkgroup", login=CFG["ODOO_USER"],
                   key=CFG["ODOO_API_KEY"], timeout=120, transport="jsonrpc")
    partners = c.execute_kw("res.partner", "search_read", [[]], {"fields": ["id", "name", "active"], "limit": 30000})
    by_name = {}
    for p in partners:
        k = fold(p["name"])
        if k and (k not in by_name or (p["active"] and not by_name[k]["active"])):
            by_name[k] = p

    rows = []
    create = {}
    for _, r in out.iterrows():
        if abs(r["adj"]) < 0.005:
            continue
        name_for_match = r["sgc_name"] or r["pgre_name"]
        hit = by_name.get(fold(name_for_match)) if name_for_match else None
        if r["sgc_name"] and not hit:
            hit = by_name.get(fold(r["sgc_name"]))
        if hit:
            rows.append({
                "company": r["co"], "partner_name": hit["name"], "partner_id": hit["id"],
                "pgre_name": r["pgre_name"], "sgc_name": r["sgc_name"],
                "pgre_balance": round(r["pgre"], 2), "sgc_balance": round(r["sgc"], 2),
                "adjustment": round(r["adj"], 2), "scenario": "JV",
            })
        else:
            # PGRE-only customer: create a partner (one per name) and JV the target
            nm = r["pgre_name"] or r["sgc_name"]
            create.setdefault(fold(nm), {"name": nm, "companies": set(), "pgre": 0.0, "sgc": 0.0})
            create[fold(nm)]["companies"].add(r["co"])
            create[fold(nm)]["pgre"] += r["pgre"]
            create[fold(nm)]["sgc"] += r["sgc"]
            rows.append({
                "company": r["co"], "partner_name": nm, "partner_id": None,
                "pgre_name": r["pgre_name"], "sgc_name": r["sgc_name"],
                "pgre_balance": round(r["pgre"], 2), "sgc_balance": round(r["sgc"], 2),
                "adjustment": round(r["adj"], 2), "scenario": "CREATE_PARTNER_JV",
            })

    reg = pd.DataFrame(rows).sort_values(["company", "adjustment"], key=lambda s: s.abs() if s.name == "adjustment" else s)
    reg.to_csv(EV / "ar_fix_exact_register.csv", index=False)

    print("register rows", len(reg), "| total adjustment", round(reg.adjustment.sum(), 2))
    print("JV", (reg.scenario == "JV").sum(), round(reg[reg.scenario == "JV"].adjustment.sum(), 2),
          "| CREATE", (reg.scenario == "CREATE_PARTNER_JV").sum(), round(reg[reg.scenario == "CREATE_PARTNER_JV"].adjustment.sum(), 2))
    print("\nPGRE partner total", round(pagg.pgre.sum(), 2), "| SGC", round(sagg.sgc.sum(), 2), "| diff", round(pagg.pgre.sum() - sagg.sgc.sum(), 2))
    print("register pgre", round(reg.pgre_balance.sum(), 2), "| sgc", round(reg.sgc_balance.sum(), 2), "| adj", round(reg.adjustment.sum(), 2))
    print("\npartners to create:")
    for k, v in create.items():
        print(f"  {v['name'][:55]:57s} companies={sorted(v['companies'])} pgre={v['pgre']:,.2f} sgc={v['sgc']:,.2f}")
    print("\ntop 25:")
    print(reg.reindex(reg.adjustment.abs().sort_values(ascending=False).index).head(25)[
        ["company", "partner_name", "partner_id", "pgre_balance", "sgc_balance", "adjustment", "scenario"]
    ].to_string(index=False))

    # unallocated reclass
    pu = pg[pg.partner == ""].groupby("co").balance.sum().rename("pgre_unalloc")
    su = sg[sg.partner == ""].groupby("co").balance.sum().rename("sgc_unalloc")
    u = pd.concat([pu, su], axis=1).fillna(0)
    u["reclass"] = (u.pgre_unalloc - u.sgc_unalloc).round(2)
    u.to_csv(EV / "ar_fix_exact_unalloc.csv")
    print("\nunallocated reclass total", round(u.reclass.sum(), 2))
    print("net total check", round(reg.adjustment.sum() + u.reclass.sum(), 2), "(target -174,136.21)")


if __name__ == "__main__":
    main()
