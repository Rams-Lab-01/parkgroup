"""Assign a project to every PGRE and SGC AR line at 31 October 2026."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
EV = ROOT / "evidence"
sys.path.insert(0, r"C:\Parkgroup Data\odoo_mcp")
from pgre_client import OdooClient  # noqa: E402

CFG = json.loads(Path(r"C:\Users\USER\.config\gencode\opencode.json").read_text(encoding="utf-8"))["mcp"]["odoo"]["environment"]
for line in Path(r"C:\Parkgroup Data\odoo_mcp\.env").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

PROJECT_NAMES = {
    "BR1": "Park Beach Residence I (BR1)",
    "BR2": "Park Beach Residence II (BR2)",
    "RES": "Park Residency (RES)",
    "GOLF": "Park Golf Views (GOLF)",
    "ACT1": "Ajman Creek Tower 1 (ACT1)",
    "ACT2": "Ajman Creek Tower 2 (ACT2)",
    "GLAM": "Glam Residence (GLAM)",
    "": "Unassigned",
}
PROJECT_ORDER = ["BR1", "BR2", "RES", "GOLF", "ACT1", "ACT2", "GLAM", ""]


def map_text(*parts) -> str:
    t = " ".join(str(p) for p in parts if p)
    t = re.sub(r"\s+", " ", t.upper())
    if "PARK BEACH RESIDENCE II" in t or "PBR2" in t or "PBR 2" in t:
        return "BR2"
    if "PARK BEACH RESIDENCE" in t or "PBR1" in t or "PBR 1" in t:
        return "BR1"
    if "PARK RESIDENCY" in t:
        return "RES"
    if "PARK GOLF" in t or "PGV" in t:
        return "GOLF"
    if "AJMAN CREEK TOWER 1" in t or "ACT1" in t:
        return "ACT1"
    if "AJMAN CREEK TOWER 2" in t or "ACT2" in t:
        return "ACT2"
    if "GLAM" in t:
        return "GLAM"
    return ""


def chunks(seq, n=2000):
    seq = list(seq)
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def main():
    pg = OdooClient(timeout=180)
    sg = OdooClient(url=CFG["ODOO_URL"], db="sgc_mt_parkgroup", login=CFG["ODOO_USER"],
                    key=CFG["ODOO_API_KEY"], timeout=180, transport="jsonrpc")
    pgl = pd.read_csv(EV / "ar_lines_pgre_31oct.csv")
    sgl = pd.read_csv(EV / "ar_lines_sgc_31oct.csv")

    # ---------------------------------------------------------------- PGRE
    plines = {}
    for b in chunks(pgl["id"].tolist()):
        for r in pg.execute_kw("account.move.line", "read", [b], {"fields": ["id", "move_id", "x_studio_property"]}):
            plines[r["id"]] = r
    pids = {r["x_studio_property"][0] for r in plines.values() if r.get("x_studio_property")}
    products = {p["id"]: p for p in pg.execute_kw(
        "product.template", "read", [list(pids)],
        {"fields": ["id", "name", "project_worksite_id", "project_id", "project_type", "master_community", "building_name"]})}
    pgre_rows = []
    for r in pgl.itertuples():
        rec = plines.get(r.id, {})
        prod = products.get((rec.get("x_studio_property") or [0])[0], {})
        worksite = (prod.get("project_worksite_id") or [None, ""])[1] if prod.get("project_worksite_id") else ""
        proj = (prod.get("project_id") or [None, ""])[1] if prod.get("project_id") else ""
        code = map_text(worksite, proj, prod.get("master_community"), prod.get("building_name"))
        source = "Native - unit product" if code else ""
        if not code:
            code = map_text(r.journal, r.move)
            source = "Fallback - journal/document" if code else "Unassigned"
        pgre_rows.append({"id": r.id, "project_code": code, "project_name": PROJECT_NAMES[code],
                          "project_source": source})
    pgdf = pd.DataFrame(pgre_rows)
    pgdf.to_csv(EV / "ar_lines_pgre_31oct_projects.csv", index=False)

    # ---------------------------------------------------------------- SGC
    slines = {}
    for b in chunks(sgl["id"].tolist()):
        for r in sg.execute_kw("account.move.line", "read", [b], {"fields": ["id", "move_id", "escrow_project_id"]}):
            slines[r["id"]] = r
    move_ids = {r["move_id"][0] for r in slines.values() if r.get("move_id")}
    moves = {m["id"]: m for m in sg.execute_kw(
        "account.move", "read", [list(move_ids)],
        {"fields": ["id", "name", "project_id", "property_id", "property_unit_no"]})}
    unit_ids = {m["property_id"][0] for m in moves.values() if m.get("property_id")}
    units = {u["id"]: u for u in sg.execute_kw(
        "property.details", "read", [list(unit_ids)], {"fields": ["id", "name", "project_id"]})}
    projects = {p["id"]: p for p in sg.search_read("property.project", [], ["id", "name", "code"], limit=50)}
    sgc_rows = []
    for r in sgl.itertuples():
        rec = slines.get(r.id, {})
        esc = (rec.get("escrow_project_id") or [None, ""])[1] if rec.get("escrow_project_id") else ""
        mv = moves.get((rec.get("move_id") or [0])[0], {})
        mvp = (mv.get("project_id") or [None, ""])[1] if mv.get("project_id") else ""
        unit = units.get((mv.get("property_id") or [0])[0], {})
        unitp = (unit.get("project_id") or [None, ""])[1] if unit.get("project_id") else ""
        code = map_text(esc, mvp, unitp)
        if code:
            source = "Native - " + ("line escrow" if esc else ("move project" if mvp else "unit project"))
        else:
            code = map_text(r.journal, r.move)
            source = "Fallback - journal/document" if code else "Unassigned"
        sgc_rows.append({"id": r.id, "project_code": code, "project_name": PROJECT_NAMES[code],
                         "project_source": source, "escrow_project": esc, "move_project": mvp,
                         "unit_project": unitp})
    sgdf = pd.DataFrame(sgc_rows)
    sgdf.to_csv(EV / "ar_lines_sgc_31oct_projects.csv", index=False)

    print("PGRE coverage")
    print(pgdf.groupby(["project_source"]).size().to_string())
    print(pgdf.groupby(["project_code", "project_name"]).agg(n=("id", "size")).to_string())
    print("\nSGC coverage")
    print(sgdf.groupby(["project_source"]).size().to_string())
    print(sgdf.groupby(["project_code", "project_name"]).agg(n=("id", "size")).to_string())

    # ---------------------------------------------------------------- pairs
    pairs = pd.read_csv(EV / "ar_line_pairs_31oct.csv", dtype={"pgre_id": "Int64", "sgc_id": "Int64"})
    pgmap = pgdf.set_index("id")[["project_code", "project_name"]]
    sgmap = sgdf.set_index("id")[["project_code", "project_name"]]
    pairs["project_pgre_code"] = pairs["pgre_id"].map(lambda x: pgmap["project_code"].get(int(x), "") if pd.notna(x) else "")
    pairs["project_pgre"] = pairs["pgre_id"].map(lambda x: pgmap["project_name"].get(int(x), "Unassigned") if pd.notna(x) else "")
    pairs["project_sgc_code"] = pairs["sgc_id"].map(lambda x: sgmap["project_code"].get(int(x), "") if pd.notna(x) else "")
    pairs["project_sgc"] = pairs["sgc_id"].map(lambda x: sgmap["project_name"].get(int(x), "Unassigned") if pd.notna(x) else "")

    def common(r):
        p, s = r["project_pgre_code"], r["project_sgc_code"]
        if p and s:
            return (p, PROJECT_NAMES[p], "Same" if p == s else "Different")
        if p:
            return (p, PROJECT_NAMES[p], "PGRE only")
        if s:
            return (s, PROJECT_NAMES[s], "SGC only")
        return ("", "Unassigned", "Unassigned")

    cm = pairs.apply(common, axis=1)
    pairs["project_common_code"] = [x[0] for x in cm]
    pairs["project_common"] = [x[1] for x in cm]
    pairs["project_flag"] = [x[2] for x in cm]
    pairs["project_order"] = pairs["project_common_code"].map({c: i for i, c in enumerate(PROJECT_ORDER)}).fillna(99).astype(int)
    pairs.to_csv(EV / "ar_line_pairs_31oct_projects.csv", index=False)

    print("\nProject flags")
    print(pairs["project_flag"].value_counts().to_string())
    print("\nMatched pairs with different project tags", ((pairs["status"] == "Matched") & (pairs["project_flag"] == "Different")).sum())

    # ---------------------------------------------------------------- summary
    rows = []
    for company, d in pairs.groupby("company", sort=False):
        for code in PROJECT_ORDER:
            g = d[d["project_common_code"] == code]
            if g.empty:
                continue
            pbal = round(g["balance_pgre"].sum(), 2)
            sbal = round(g["balance_sgc"].sum(), 2)
            rows.append({
                "company": company, "project_code": code, "project": PROJECT_NAMES[code],
                "pgre_debit": round(g["debit_pgre"].sum(), 2),
                "pgre_credit": round(g["credit_pgre"].sum(), 2),
                "pgre_balance": pbal,
                "sgc_debit": round(g["debit_sgc"].sum(), 2),
                "sgc_credit": round(g["credit_sgc"].sum(), 2),
                "sgc_balance": sbal,
                "difference": round(pbal - sbal, 2),
                "adjustment": round(pbal - sbal, 2),
                "sgc_after": pbal,
                "residual": 0.0,
                "pgre_lines": int(g["pgre_id"].notna().sum()),
                "sgc_lines": int(g["sgc_id"].notna().sum()),
                "matched": int((g["status"] == "Matched").sum()),
                "only_pgre": int((g["status"] == "Only PGRE").sum()),
                "only_sgc": int((g["status"] == "Only SGC").sum()),
                "project_diff": int((g["project_flag"] == "Different").sum()),
            })
    ps = pd.DataFrame(rows)
    ps.to_csv(EV / "project_summary_31oct.csv", index=False)

    cov = []
    for code in PROJECT_ORDER:
        p = pgdf[pgdf["project_code"] == code]
        s = sgdf[sgdf["project_code"] == code]
        cov.append({
            "project_code": code, "project": PROJECT_NAMES[code],
            "pgre_native": int(p["project_source"].str.startswith("Native").sum()),
            "pgre_fallback": int((p["project_source"] == "Fallback - journal/document").sum()),
            "pgre_unassigned": int((p["project_source"] == "Unassigned").sum()),
            "sgc_native": int(s["project_source"].str.startswith("Native").sum()),
            "sgc_fallback": int((s["project_source"] == "Fallback - journal/document").sum()),
            "sgc_unassigned": int((s["project_source"] == "Unassigned").sum()),
        })
    pd.DataFrame(cov).to_csv(EV / "project_coverage.csv", index=False)
    print("\nProject summary totals by project")
    print(ps.groupby(["project_code", "project"]).agg(
        pgre=("pgre_balance", "sum"), sgc=("sgc_balance", "sum"),
        diff=("difference", "sum"), n=("pgre_lines", "sum")).to_string())
    print("\nCheck unit totals")
    for company, d in pairs.groupby("company", sort=False):
        print(f"  {company[:42]:44s} pairs {d['balance_pgre'].sum():>15,.2f} / {d['balance_sgc'].sum():>15,.2f}  summary {ps[ps.company==company]['pgre_balance'].sum():>15,.2f} / {ps[ps.company==company]['sgc_balance'].sum():>15,.2f}")


if __name__ == "__main__":
    main()
