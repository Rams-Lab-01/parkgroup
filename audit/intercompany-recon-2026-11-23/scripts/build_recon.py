"""Build the pgre vs sgc customer/vendor and intercompany reconciliation.

Outputs (evidence/):
  recon_documents.csv               one row per document pair / exception
  partner_map.csv                   partner crosswalk with evidence
  partner_statement_comparison.csv  side-by-side statement totals per partner
  company_summary.csv               side-by-side totals per company
  system_summary.csv                headline totals and the GL bridge
  intercompany_matrix.csv           company x group-counterparty balances, both systems
  intercompany_summary.csv          pair-level cross-system and mirror differences
  exceptions_summary.csv            document exceptions by status and company
"""
from __future__ import annotations

import csv
import re
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
EV = ROOT / "evidence"

COMPANY_CODE = {
    "AIWA REAL ESTATE DEVELOPMENT LLC": "AIWA",
    "PARK GROUP INVESTMENT LLC": "PGI",
    "PARK HOMES INTERNATIONAL REAL ESTATE LLC": "PHI",
    "PARK INV PROPERTIES LLC": "PINV",
    "PARK REAL ESTATE DEVELOPMENT LLC OPC": "PRED",
    "PARK RESIDENCY REAL ESTATE DEVELOPMENT LLC": "PRES",
    "PBR REAL ESTATE DEVELOPMENT LLC OPC": "PBR",
}
ENTITY_ORDER = ["AIWA", "PGI", "PHI", "PINV", "PRED", "PRES", "PBR", "PGS"]


def canon_company(s: str) -> str:
    s = str(s or "").upper().replace(" I N V ", " INV ")
    return re.sub(r"\s+", " ", s).strip()


def canon_doc(s: str) -> str:
    s = str(s or "").strip()
    return re.sub(r"\s*\[[A-Z0-9]+\]$", "", s)


def norm_partner(s: str) -> str:
    s = str(s or "").upper().replace("&", " AND ")
    s = re.sub(r"[.,'\"()\\/]", " ", s)
    s = re.sub(r"\bI N V\b", "INV", s)
    s = re.sub(r"\bL L C\b", "LLC", s)
    return re.sub(r"\s+", " ", s).strip()


def entity_of_partner(name: str) -> str:
    n = norm_partner(name)
    if "PAYABLE" in n:
        if "PGI" in n:
            return "PGI"
        if "AIWA" in n:
            return "AIWA"
        if "PBR1" in n or "PBR" in n:
            return "PBR"
    if "PARK GROUP SALES" in n or re.search(r"\bPGS\b", n):
        return "PGS"
    if n.startswith("PARK GROUP INVESTMENT"):
        return "PGI"
    if n.startswith("PARK HOMES"):
        return "PHI"
    if n.startswith("PARK INV"):
        return "PINV"
    if n.startswith("PARK REAL ESTATE DEVELOPMENT") or n == "PARK REAL ESTATE":
        return "PRED"
    if n.startswith("PARK RESIDENCY"):
        return "PRES"
    if n.startswith("PBR REAL ESTATE") or n.startswith("PBR1"):
        return "PBR"
    if n.startswith("AIWA"):
        return "AIWA"
    return ""


def money(x) -> float:
    try:
        return round(float(x), 2)
    except (TypeError, ValueError):
        return 0.0


def load(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def build_documents() -> pd.DataFrame:
    frames = {}
    for label in ("pgre", "sgc"):
        df = load(EV / f"moves_{label}.csv")
        df["co"] = df["company"].map(canon_company)
        df["doc"] = df["name"].map(canon_doc).str.upper()
        for c in ("amount_total", "residual"):
            df[c] = df[c].map(money)
        df["pn"] = df["partner"].map(norm_partner)
        frames[label] = df

    P, S = frames["pgre"], frames["sgc"]
    PK = P.set_index(["co", "doc", "move_type"])
    SK = S.set_index(["co", "doc", "move_type"])
    keys = list(dict.fromkeys(list(PK.index) + list(SK.index)))

    rows = []
    for k in keys:
        p = PK.loc[k] if k in PK.index else None
        s = SK.loc[k] if k in SK.index else None
        if p is not None and s is not None:
            amount_diff = money(s["amount_total"] - p["amount_total"])
            residual_diff = money(s["residual"] - p["residual"])
            if abs(amount_diff) < 0.005 and abs(residual_diff) < 0.005:
                status = "MATCHED"
            elif abs(amount_diff) >= 0.005 and abs(residual_diff) < 0.005:
                status = "AMOUNT_DIFF"
            elif abs(amount_diff) < 0.005 and abs(residual_diff) >= 0.005:
                status = "PAYMENT_DIFF"
            else:
                status = "AMOUNT_AND_PAYMENT_DIFF"
            rows.append({
                "company": k[0], "doc": k[1], "move_type": k[2],
                "partner_pgre": p["partner"], "partner_sgc": s["partner"],
                "date_pgre": p["date"], "date_sgc": s["date"],
                "amount_pgre": p["amount_total"], "amount_sgc": s["amount_total"],
                "amount_diff": amount_diff,
                "residual_pgre": p["residual"], "residual_sgc": s["residual"],
                "residual_diff": residual_diff,
                "state_pgre": p["payment_state"], "state_sgc": s["payment_state"],
                "status": status, "pair_doc": "", "note": "",
            })
        elif p is not None:
            rows.append({
                "company": k[0], "doc": k[1], "move_type": k[2],
                "partner_pgre": p["partner"], "partner_sgc": "",
                "date_pgre": p["date"], "date_sgc": "",
                "amount_pgre": p["amount_total"], "amount_sgc": 0.0,
                "amount_diff": money(-p["amount_total"]),
                "residual_pgre": p["residual"], "residual_sgc": 0.0,
                "residual_diff": money(-p["residual"]),
                "state_pgre": p["payment_state"], "state_sgc": "",
                "status": "ONLY_PGRE", "pair_doc": "", "note": "",
            })
        else:
            rows.append({
                "company": k[0], "doc": k[1], "move_type": k[2],
                "partner_pgre": "", "partner_sgc": s["partner"],
                "date_pgre": "", "date_sgc": s["date"],
                "amount_pgre": 0.0, "amount_sgc": s["amount_total"],
                "amount_diff": s["amount_total"],
                "residual_pgre": 0.0, "residual_sgc": s["residual"],
                "residual_diff": s["residual"],
                "state_pgre": "", "state_sgc": s["payment_state"],
                "status": "ONLY_SGC", "pair_doc": "", "note": "",
            })
    df = pd.DataFrame(rows)
    df["partner_map"] = df["partner_pgre"].map(norm_partner)
    df["partner_sgc_map"] = df["partner_sgc"].map(norm_partner)

    # ---- pair documents that were renumbered between the systems ----------
    free_sgc = df[df["status"] == "ONLY_SGC"].copy()
    used = set()
    for idx, p in df[df["status"] == "ONLY_PGRE"].iterrows():
        cand = free_sgc[
            (free_sgc["company"] == p["company"])
            & (free_sgc["move_type"] == p["move_type"])
            & (abs(free_sgc["amount_sgc"] - p["amount_pgre"]) < 0.005)
            & (free_sgc.index.isin(used) == False)
        ]
        if cand.empty:
            continue
        same_partner = cand[cand["partner_sgc_map"] == p["partner_map"]] if "partner_sgc_map" in cand else cand
        pool = same_partner if not same_partner.empty else cand
        j = (pool["date_sgc"].map(lambda x: abs((pd.Timestamp(x) - pd.Timestamp(p["date_pgre"])).days) if x else 99999)).idxmin()
        used.add(j)
        df.at[idx, "status"] = "RENUMBERED"
        df.at[idx, "pair_doc"] = df.at[j, "doc"]
        df.at[idx, "note"] = f"re-appears in sgc as {df.at[j, 'doc']}"
        df.at[j, "status"] = "RENUMBERED"
        df.at[j, "pair_doc"] = df.at[idx, "doc"]
        df.at[j, "note"] = f"pgre document {df.at[idx, 'doc']} renumbered"

    # ---- detect swapped document numbers ---------------------------------
    diff_idx = list(df.index[df["status"].isin(["AMOUNT_DIFF", "AMOUNT_AND_PAYMENT_DIFF"])])
    for i in diff_idx:
        if df.at[i, "note"]:
            continue
        for j in diff_idx:
            if i >= j or df.at[j, "note"]:
                continue
            if df.at[i, "company"] != df.at[j, "company"] or df.at[i, "move_type"] != df.at[j, "move_type"]:
                continue
            a, b = df.loc[i], df.loc[j]
            if (abs(a["amount_pgre"] - b["amount_sgc"]) < 0.005
                    and abs(b["amount_pgre"] - a["amount_sgc"]) < 0.005
                    and a["doc"].split("/")[:2] == b["doc"].split("/")[:2]):
                df.at[i, "status"] = "NUMBER_SWAP"
                df.at[j, "status"] = "NUMBER_SWAP"
                df.at[i, "note"] = f"amounts swapped with {b['doc']}"
                df.at[j, "note"] = f"amounts swapped with {a['doc']}"
                break

    # partner changed but otherwise matched
    for i in df.index[df["status"].isin(["MATCHED", "PAYMENT_DIFF", "AMOUNT_DIFF"])]:
        if df.at[i, "partner_map"] and df.at[i, "partner_sgc_map"] and df.at[i, "partner_map"] != df.at[i, "partner_sgc_map"]:
            df.at[i, "note"] = (df.at[i, "note"] + "; " if df.at[i, "note"] else "") + "partner record differs"

    return df.drop(columns=["partner_map", "partner_sgc_map"])


def base_partner(s: str) -> str:
    s = re.sub(r"\s*\[SUPERSEDED[^]]*\]", "", str(s or ""), flags=re.I)
    return norm_partner(s)


def build_partner_map(docs: pd.DataFrame, pb: dict[str, pd.DataFrame]) -> pd.DataFrame:
    p_names = set(pb["pgre"]["partner"]) | set()
    s_names = set(pb["sgc"]["partner"]) | set()
    for label in ("pgre", "sgc"):
        mv = load(EV / f"moves_{label}.csv")
        (p_names if label == "pgre" else s_names).update(mv["partner"])

    # document evidence, kept only as a supporting signal
    edges = Counter()
    for _, r in docs[docs["status"].isin(["MATCHED", "PAYMENT_DIFF", "AMOUNT_DIFF",
                                          "AMOUNT_AND_PAYMENT_DIFF", "NUMBER_SWAP"])].iterrows():
        p, s = r["partner_pgre"], r["partner_sgc"]
        if p and s:
            edges[(p, s)] += 1

    pbal = pb["pgre"].groupby("partner")["residual"].sum().to_dict()
    sbal = pb["sgc"].groupby("partner")["residual"].sum().to_dict()

    pbase = {x: base_partner(x) for x in p_names}
    sbase = {x: base_partner(x) for x in s_names}
    s_by_base = defaultdict(list)
    for s_, b in sbase.items():
        s_by_base[b].append(s_)

    rows = []
    mapped_p, mapped_s = set(), set()

    # 1. exact base name
    for p_, b in pbase.items():
        for s_ in s_by_base.get(b, []):
            if s_ in mapped_s:
                continue
            rows.append({"partner_pgre": p_, "partner_sgc": s_, "method": "name",
                         "confidence": "high", "document_matches": edges.get((p_, s_), 0),
                         "balance_pgre": money(pbal.get(p_, 0)), "balance_sgc": money(sbal.get(s_, 0))})
            mapped_p.add(p_); mapped_s.add(s_)

    # 2. name variant (one contains the other) + document evidence or near-equal balance
    for p_ in sorted(p_names - mapped_p):
        bp = pbase.get(p_, "")
        if len(bp) < 8:
            continue
        best = None
        for s_ in sorted(s_names - mapped_s):
            bs = sbase.get(s_, "")
            if len(bs) < 8 or not (bp in bs or bs in bp):
                continue
            bd = abs(pbal.get(p_, 0) - sbal.get(s_, 0))
            same = bd <= max(1000, 0.01 * max(abs(pbal.get(p_, 0)), abs(sbal.get(s_, 0))))
            ev = edges.get((p_, s_), 0)
            if same or ev >= 1:
                score = (0 if same else 1, -ev, bd)
                if best is None or score < best[0]:
                    best = (score, s_, ev, same)
        if best:
            _, s_, ev, same = best
            rows.append({"partner_pgre": p_, "partner_sgc": s_, "method": "name-variant",
                         "confidence": "high" if same else "medium", "document_matches": ev,
                         "balance_pgre": money(pbal.get(p_, 0)), "balance_sgc": money(sbal.get(s_, 0))})
            mapped_p.add(p_); mapped_s.add(s_)

    return pd.DataFrame(rows)


def build_partner_statements(docs: pd.DataFrame, pb: dict[str, pd.DataFrame], pmap: pd.DataFrame) -> pd.DataFrame:
    moves = {}
    for label in ("pgre", "sgc"):
        mv = load(EV / f"moves_{label}.csv")
        mv["amount_total"] = mv["amount_total"].map(money)
        mv["residual"] = mv["residual"].map(money)
        moves[label] = mv

    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for label in ("pgre", "sgc"):
        for name in pb[label]["partner"]:
            find((label, name))
        for name in moves[label]["partner"]:
            find((label, name))
    for _, r in pmap.iterrows():
        union(("pgre", r["partner_pgre"]), ("sgc", r["partner_sgc"]))

    nodes = defaultdict(list)
    for node in list(parent):
        nodes[find(node)].append(node)
    display = {}
    for root, group in nodes.items():
        sgc_active = [n for lab, n in group if lab == "sgc" and "SUPERSEDED" not in n.upper()]
        sgc_any = [n for lab, n in group if lab == "sgc"]
        pgre_any = [n for lab, n in group if lab == "pgre"]
        pool = sgc_active or sgc_any or pgre_any
        display[root] = sorted(pool, key=lambda x: (len(x), x))[0]

    stmts = []
    sign_map = {"out_invoice": 1, "out_refund": -1, "in_invoice": 1, "in_refund": -1}
    for label in ("pgre", "sgc"):
        mv = moves[label]
        mv = mv.assign(signed=mv.apply(lambda r: r["amount_total"] * sign_map[r["move_type"]], axis=1))
        for partner, g in mv[mv["move_type"].isin(["out_invoice", "out_refund"])].groupby("partner"):
            stmts.append({"system": label, "partner": partner, "metric": "customer_invoiced", "value": money(g["signed"].sum())})
            stmts.append({"system": label, "partner": partner, "metric": "open_ar", "value": money(g["residual"].sum())})
        for partner, g in mv[mv["move_type"].isin(["in_invoice", "in_refund"])].groupby("partner"):
            stmts.append({"system": label, "partner": partner, "metric": "vendor_billed", "value": money(g["signed"].sum())})
            stmts.append({"system": label, "partner": partner, "metric": "open_ap", "value": money(g["residual"].sum())})
        for _, r in pb[label].iterrows():
            metric = "ar" if r["account_type"] == "asset_receivable" else "ap"
            stmts.append({"system": label, "partner": r["partner"], "metric": metric, "value": money(r["residual"])})

    sdf = pd.DataFrame(stmts)
    sdf["root"] = sdf.apply(lambda r: find((r["system"], r["partner"])), axis=1)
    pivot = sdf.pivot_table(index="root", columns=["metric", "system"], values="value", aggfunc="sum", fill_value=0)
    pivot.columns = [f"{metric}_{system}" for metric, system in pivot.columns]
    pivot = pivot.reset_index()
    for col in ("customer_invoiced_pgre", "customer_invoiced_sgc", "vendor_billed_pgre",
                "vendor_billed_sgc", "ar_pgre", "ar_sgc", "ap_pgre", "ap_sgc",
                "open_ar_pgre", "open_ar_sgc", "open_ap_pgre", "open_ap_sgc"):
        if col not in pivot:
            pivot[col] = 0.0
    pivot["partner_display"] = pivot["root"].map(lambda r: display.get(r, ""))
    pivot["entity"] = pivot["partner_display"].map(entity_of_partner)
    pivot["matched"] = pivot["root"].map(lambda r: "MATCHED" if len({l for l, _ in nodes[r]}) > 1 else "ONE-SIDED")
    pivot["customer_invoiced_diff"] = (pivot["customer_invoiced_sgc"] - pivot["customer_invoiced_pgre"]).round(2)
    pivot["vendor_billed_diff"] = (pivot["vendor_billed_sgc"] - pivot["vendor_billed_pgre"]).round(2)
    pivot["ar_diff"] = (pivot["ar_sgc"] - pivot["ar_pgre"]).round(2)
    pivot["ap_diff"] = (pivot["ap_sgc"] - pivot["ap_pgre"]).round(2)
    pivot["total_activity_diff"] = (pivot["customer_invoiced_diff"] + pivot["vendor_billed_diff"]).round(2)
    pivot["total_balance_diff"] = (pivot["ar_diff"] + pivot["ap_diff"]).round(2)
    pivot["unapplied_ar_pgre"] = (pivot["open_ar_pgre"] - pivot["ar_pgre"]).round(2)
    pivot["unapplied_ar_sgc"] = (pivot["open_ar_sgc"] - pivot["ar_sgc"]).round(2)
    pivot["unapplied_ap_pgre"] = (pivot["ap_pgre"] + pivot["open_ap_pgre"]).round(2)
    pivot["unapplied_ap_sgc"] = (pivot["ap_sgc"] + pivot["open_ap_sgc"]).round(2)
    pivot["unapplied_ar_diff"] = (pivot["unapplied_ar_sgc"] - pivot["unapplied_ar_pgre"]).round(2)
    pivot["unapplied_ap_diff"] = (pivot["unapplied_ap_sgc"] - pivot["unapplied_ap_pgre"]).round(2)
    keep = ["partner_display", "entity", "matched",
            "customer_invoiced_pgre", "customer_invoiced_sgc", "customer_invoiced_diff",
            "vendor_billed_pgre", "vendor_billed_sgc", "vendor_billed_diff",
            "ar_pgre", "ar_sgc", "ar_diff", "ap_pgre", "ap_sgc", "ap_diff",
            "open_ar_pgre", "open_ar_sgc", "unapplied_ar_pgre", "unapplied_ar_sgc",
            "open_ap_pgre", "open_ap_sgc", "unapplied_ap_pgre", "unapplied_ap_sgc",
            "total_balance_diff"]
    return pivot[keep].sort_values("total_balance_diff", key=lambda s: s.abs(), ascending=False)


def build_partner_company(pb: dict[str, pd.DataFrame], pmap: pd.DataFrame) -> pd.DataFrame:
    moves = {}
    for label in ("pgre", "sgc"):
        mv = load(EV / f"moves_{label}.csv")
        mv["amount_total"] = mv["amount_total"].map(money)
        mv["residual"] = mv["residual"].map(money)
        moves[label] = mv

    mapping = {}
    for _, r in pmap.iterrows():
        mapping.setdefault(r["partner_pgre"], r["partner_sgc"])

    rows = []
    sign_map = {"out_invoice": 1, "out_refund": -1, "in_invoice": 1, "in_refund": -1}
    for label in ("pgre", "sgc"):
        mv = moves[label]
        mv = mv.assign(signed=mv.apply(lambda r: r["amount_total"] * sign_map[r["move_type"]], axis=1))
        agg = {}
        for (company, partner), g in mv[mv["move_type"].isin(["out_invoice", "out_refund"])].groupby(["company", "partner"]):
            key = (canon_company(company), mapping.get(partner, partner) if label == "pgre" else partner)
            a = agg.setdefault(key, {"customer_invoiced": 0.0, "open_ar": 0.0, "vendor_billed": 0.0, "open_ap": 0.0})
            a["customer_invoiced"] += money(g["signed"].sum())
            a["open_ar"] += money(g["residual"].sum())
        for (company, partner), g in mv[mv["move_type"].isin(["in_invoice", "in_refund"])].groupby(["company", "partner"]):
            key = (canon_company(company), mapping.get(partner, partner) if label == "pgre" else partner)
            a = agg.setdefault(key, {"customer_invoiced": 0.0, "open_ar": 0.0, "vendor_billed": 0.0, "open_ap": 0.0})
            a["vendor_billed"] += money(g["signed"].sum())
            a["open_ap"] += money(g["residual"].sum())
        for (company, partner), g in pb[label].groupby(["company", "partner"]):
            key = (canon_company(company), mapping.get(partner, partner) if label == "pgre" else partner)
            a = agg.setdefault(key, {"customer_invoiced": 0.0, "open_ar": 0.0, "vendor_billed": 0.0, "open_ap": 0.0})
            a["ar"] = a.get("ar", 0.0) + money(g.loc[g["account_type"] == "asset_receivable", "residual"].sum())
            a["ap"] = a.get("ap", 0.0) + money(g.loc[g["account_type"] == "liability_payable", "residual"].sum())
        for (company, partner), a in agg.items():
            a["system"] = label
            a["company"] = company
            a["partner"] = partner
            rows.append(a)

    df = pd.DataFrame(rows).fillna(0.0)
    df["root"] = df["company"] + "|" + df["partner"].map(norm_partner)
    pivot = df.pivot_table(index=["root", "company", "partner"], columns="system",
                           values=["customer_invoiced", "open_ar", "ar", "vendor_billed", "open_ap", "ap"],
                           aggfunc="sum", fill_value=0)
    pivot.columns = [f"{m}_{s}" for m, s in pivot.columns]
    pivot = pivot.reset_index()
    for m in ("customer_invoiced", "open_ar", "ar", "vendor_billed", "open_ap", "ap"):
        for s in ("pgre", "sgc"):
            if f"{m}_{s}" not in pivot:
                pivot[f"{m}_{s}"] = 0.0
    pivot["customer_invoiced_diff"] = (pivot["customer_invoiced_sgc"] - pivot["customer_invoiced_pgre"]).round(2)
    pivot["vendor_billed_diff"] = (pivot["vendor_billed_sgc"] - pivot["vendor_billed_pgre"]).round(2)
    pivot["ar_diff"] = (pivot["ar_sgc"] - pivot["ar_pgre"]).round(2)
    pivot["ap_diff"] = (pivot["ap_sgc"] - pivot["ap_pgre"]).round(2)
    pivot["unapplied_ar_pgre"] = (pivot["open_ar_pgre"] - pivot["ar_pgre"]).round(2)
    pivot["unapplied_ar_sgc"] = (pivot["open_ar_sgc"] - pivot["ar_sgc"]).round(2)
    pivot["unapplied_ap_pgre"] = (pivot["ap_pgre"] + pivot["open_ap_pgre"]).round(2)
    pivot["unapplied_ap_sgc"] = (pivot["ap_sgc"] + pivot["open_ap_sgc"]).round(2)
    pivot["total_balance_diff"] = (pivot["ar_diff"] + pivot["ap_diff"]).round(2)
    out = pivot[["company", "partner", "customer_invoiced_pgre", "customer_invoiced_sgc", "customer_invoiced_diff",
                 "open_ar_pgre", "open_ar_sgc", "unapplied_ar_pgre", "unapplied_ar_sgc", "ar_pgre", "ar_sgc", "ar_diff",
                 "vendor_billed_pgre", "vendor_billed_sgc", "vendor_billed_diff",
                 "open_ap_pgre", "open_ap_sgc", "unapplied_ap_pgre", "unapplied_ap_sgc", "ap_pgre", "ap_sgc", "ap_diff",
                 "total_balance_diff"]]
    return out.sort_values("total_balance_diff", key=lambda x: x.abs(), ascending=False)


def build_company_summary(docs: pd.DataFrame, pb: dict[str, pd.DataFrame]) -> pd.DataFrame:
    mv = {}
    for label in ("pgre", "sgc"):
        df = load(EV / f"moves_{label}.csv")
        df["amount_total"] = df["amount_total"].map(money)
        df["co"] = df["company"].map(canon_company)
        mv[label] = df

    companies = {}
    for df in pb.values():
        for raw in df["company"]:
            companies.setdefault(canon_company(raw), raw)
    for df in mv.values():
        for raw in df["company"]:
            companies.setdefault(canon_company(raw), raw)

    rows = []
    for canon, raw in sorted(companies.items()):
        row = {"company": canon, "code": COMPANY_CODE.get(canon, "")}
        for label in ("pgre", "sgc"):
            b = pb[label][pb[label]["company"].map(canon_company) == canon]
            row[f"ar_{label}"] = money(b.loc[b["account_type"] == "asset_receivable", "residual"].sum())
            row[f"ap_{label}"] = money(b.loc[b["account_type"] == "liability_payable", "residual"].sum())
            m = mv[label][mv[label]["co"] == canon]
            om = m[m["move_type"].isin(["out_invoice", "out_refund"])]
            im = m[m["move_type"].isin(["in_invoice", "in_refund"])]
            row[f"invoiced_{label}"] = money(om[om.move_type == "out_invoice"]["amount_total"].sum() - om[om.move_type == "out_refund"]["amount_total"].sum())
            row[f"billed_{label}"] = money(im[im.move_type == "in_invoice"]["amount_total"].sum() - im[im.move_type == "in_refund"]["amount_total"].sum())
            row[f"docs_{label}"] = len(m)
        row["ar_diff"] = money(row["ar_sgc"] - row["ar_pgre"])
        row["ap_diff"] = money(row["ap_sgc"] - row["ap_pgre"])
        row["invoiced_diff"] = money(row["invoiced_sgc"] - row["invoiced_pgre"])
        row["billed_diff"] = money(row["billed_sgc"] - row["billed_pgre"])
        row["net_pgre"] = money(row["ar_pgre"] + row["ap_pgre"])
        row["net_sgc"] = money(row["ar_sgc"] + row["ap_sgc"])
        row["net_diff"] = money(row["net_sgc"] - row["net_pgre"])
        rows.append(row)
    df = pd.DataFrame(rows)
    total = {c: df[c].sum() for c in df.columns if c not in ("company", "code")}
    total["company"] = "TOTAL"; total["code"] = ""
    return pd.concat([df, pd.DataFrame([total])], ignore_index=True)


def build_system_summary(pb: dict[str, pd.DataFrame]) -> pd.DataFrame:
    rows = []
    for label in ("pgre", "sgc"):
        b = pb[label]
        un = load(EV / f"unallocated_{label}.csv")
        un["residual"] = un["residual"].map(money)
        ar = money(b.loc[b["account_type"] == "asset_receivable", "residual"].sum())
        ap = money(b.loc[b["account_type"] == "liability_payable", "residual"].sum())
        uar = money(un.loc[un["account_type"] == "asset_receivable", "residual"].sum())
        uap = money(un.loc[un["account_type"] == "liability_payable", "residual"].sum())
        rows.append({
            "system": label,
            "partners_with_balance": b["partner"].nunique(),
            "ar_partnered": ar, "ap_partnered": ap, "net_partnered": money(ar + ap),
            "ar_unallocated": uar, "ap_unallocated": uap, "net_unallocated": money(uar + uap),
            "ar_total": money(ar + uar), "ap_total": money(ap + uap), "net_total": money(ar + ap + uar + uap),
        })
    df = pd.DataFrame(rows).set_index("system")
    diff = (df.loc["sgc"] - df.loc["pgre"]).to_dict()
    diff["system"] = "DIFFERENCE"
    diff["partners_with_balance"] = df.loc["sgc", "partners_with_balance"] - df.loc["pgre", "partners_with_balance"]
    return pd.concat([df, pd.DataFrame([diff]).set_index("system")]).reset_index()


def build_intercompany(pb: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, pd.DataFrame]:
    rows = []
    for label in ("pgre", "sgc"):
        b = pb[label].copy()
        b["entity"] = b["partner"].map(entity_of_partner)
        b["company_code"] = b["company"].map(lambda x: COMPANY_CODE.get(canon_company(x), ""))
        # PRED's internal commission is posted to a self-partner record; its
        # economic counterparty is PRES (which carries the mirror receivable).
        self_pred = (b["company_code"] == "PRED") & (b["entity"] == "PRED")
        b.loc[self_pred, "entity"] = "PRES"
        b = b[b["entity"] != ""]
        for (comp_code, ent, atype), g in b.groupby(["company_code", "entity", "account_type"]):
            rows.append({
                "system": label, "company_code": comp_code,
                "counterparty": ent, "account_type": atype, "residual": money(g["residual"].sum()),
            })
    long = pd.DataFrame(rows)
    wide = long.pivot_table(index=["company_code", "counterparty"], columns=["system", "account_type"], values="residual", aggfunc="sum", fill_value=0)
    wide.columns = [f"{atype}_{sysname}" for sysname, atype in wide.columns]
    wide = wide.reset_index()
    for col in ("asset_receivable_pgre", "asset_receivable_sgc", "liability_payable_pgre", "liability_payable_sgc"):
        if col not in wide:
            wide[col] = 0.0
    wide["ar_pgre"] = wide["asset_receivable_pgre"]
    wide["ap_pgre"] = wide["liability_payable_pgre"]
    wide["ar_sgc"] = wide["asset_receivable_sgc"]
    wide["ap_sgc"] = wide["liability_payable_sgc"]
    wide["net_pgre"] = wide["ar_pgre"] + wide["ap_pgre"]
    wide["net_sgc"] = wide["ar_sgc"] + wide["ap_sgc"]
    wide["diff_net"] = wide["net_sgc"] - wide["net_pgre"]
    wide = wide[["company_code", "counterparty", "ar_pgre", "ap_pgre", "net_pgre", "ar_sgc", "ap_sgc", "net_sgc", "diff_net"]]
    wide = wide.sort_values("diff_net", key=lambda s: s.abs(), ascending=False)

    # pair-level: mirror test inside each system and cross-system difference
    def net_for(system, book, cp):
        m = wide[(wide["company_code"] == book) & (wide["counterparty"] == cp)]
        return money(m[f"net_{system}"].sum()) if not m.empty else 0.0

    pairs = set()
    for _, r in wide.iterrows():
        pairs.add((r["company_code"], r["counterparty"]))
        pairs.add((r["counterparty"], r["company_code"]))
    srows = []
    for a, b in sorted(pairs):
        if a == b or a == "PGS" or b == "PGS":
            continue
        if ENTITY_ORDER.index(a) > ENTITY_ORDER.index(b):
            continue
        ab_p = net_for("pgre", a, b)
        ba_p = net_for("pgre", b, a)
        ab_s = net_for("sgc", a, b)
        ba_s = net_for("sgc", b, a)
        srows.append({
            "entity_a": a, "entity_b": b,
            "a_books_b_pgre": ab_p, "b_books_a_pgre": ba_p, "pgre_mirror_gap": money(ab_p + ba_p),
            "a_books_b_sgc": ab_s, "b_books_a_sgc": ba_s, "sgc_mirror_gap": money(ab_s + ba_s),
            "net_diff": money((ab_s + ba_s) - (ab_p + ba_p)),
        })
    summary = pd.DataFrame(srows)
    return wide, summary


def classify_one_sided(docs: pd.DataFrame) -> pd.DataFrame:
    import difflib

    moves = {label: load(EV / f"moves_{label}.csv") for label in ("pgre", "sgc")}
    for label, df in moves.items():
        df["amount_total"] = df["amount_total"].map(money)
        df["pn"] = df["partner"].map(norm_partner)
        df["co"] = df["company"].map(canon_company)
    status_lookup = {}
    for _, r in docs.iterrows():
        if r["doc_pgre"]:
            status_lookup[(r["company"], r["doc_pgre"], r["move_type"])] = r["status"]
        if r["doc_sgc"]:
            status_lookup[(r["company"], canon_doc(r["doc_sgc"]), r["move_type"])] = r["status"]

    kinds = []
    dup_refs = []
    for _, r in docs.iterrows():
        kind, ref = "", ""
        if r["status"] in ("ONLY_PGRE", "ONLY_SGC"):
            if r["status"] == "ONLY_SGC":
                amt, date, partner, other = r["amount_sgc"], r["date_sgc"], r["partner_sgc"], moves["pgre"]
            else:
                amt, date, partner, other = r["amount_pgre"], r["date_pgre"], r["partner_pgre"], moves["sgc"]
            cand = other[(other["co"] == r["company"]) & (other["move_type"] == r["move_type"])
                         & ((other["amount_total"] - amt).abs() < 0.02)
                         & (other["pn"] == norm_partner(partner))]
            if cand.empty:
                kind = "ONLY_SGC_NEW" if r["status"] == "ONLY_SGC" else "ONLY_PGRE_NEW"
            else:
                o = cand.iloc[0]
                ostatus = status_lookup.get((r["company"], o["name"], r["move_type"]), "?")
                ref = o["name"]
                if ostatus in ("ONLY_PGRE", "ONLY_SGC"):
                    kind = "UNPAIRED_COUNTERPART"
                else:
                    kind = "DUPLICATE_SGC" if r["status"] == "ONLY_SGC" else "DUPLICATE_PGRE"
        elif r["status"] in ("AMOUNT_DIFF", "AMOUNT_AND_PAYMENT_DIFF"):
            kind = "AMOUNT_DIFF"
        elif r["status"] == "PAYMENT_DIFF":
            kind = "PAYMENT_STATUS"
        elif r["status"] == "RENUMBERED":
            kind = "RENUMBERED"
        kinds.append(kind)
        dup_refs.append(ref)
    docs["exception_type"] = kinds
    docs["counterpart_doc"] = dup_refs

    def partner_changed(r):
        a, b = norm_partner(r["partner_pgre"]), norm_partner(r["partner_sgc"])
        if not a or not b or a == b:
            return False
        return difflib.SequenceMatcher(None, a, b).ratio() < 0.5

    docs["partner_misbind"] = docs.apply(
        lambda r: r["status"] in ("MATCHED", "PAYMENT_DIFF", "AMOUNT_DIFF", "AMOUNT_AND_PAYMENT_DIFF", "RENUMBERED")
        and partner_changed(r), axis=1)
    return docs


def main() -> None:
    pb = {label: load(EV / f"partner_balances_{label}.csv") for label in ("pgre", "sgc")}
    for df in pb.values():
        df["residual"] = df["residual"].map(money)

    docs = pd.read_csv(EV / "recon_documents_v2.csv")
    docs["amount_pgre"] = docs["amount_pgre"].map(money)
    docs["amount_sgc"] = docs["amount_sgc"].map(money)
    docs["amount_diff"] = docs["amount_diff"].map(money)
    docs["residual_pgre"] = docs["residual_pgre"].map(money)
    docs["residual_sgc"] = docs["residual_sgc"].map(money)
    docs["residual_diff"] = docs["residual_diff"].map(money)
    docs = classify_one_sided(docs)
    sign = {"out_invoice": 1, "in_invoice": 1, "out_refund": -1, "in_refund": -1}
    docs["signed_pgre"] = docs.apply(lambda r: money(r["amount_pgre"] * sign.get(r["move_type"], 1)), axis=1)
    docs["signed_sgc"] = docs.apply(lambda r: money(r["amount_sgc"] * sign.get(r["move_type"], 1)), axis=1)
    docs.to_csv(EV / "recon_documents.csv", index=False)
    print("documents:", len(docs), dict(Counter(docs["status"])))

    pmap = build_partner_map(docs, pb)
    pmap.to_csv(EV / "partner_map.csv", index=False)
    print("partner map edges:", len(pmap), dict(Counter(pmap["method"])))

    stmts = build_partner_statements(docs, pb, pmap)
    stmts.to_csv(EV / "partner_statement_comparison.csv", index=False)
    print("partner statements:", len(stmts))

    pc = build_partner_company(pb, pmap)
    pc.to_csv(EV / "partner_company_comparison.csv", index=False)
    print("partner-by-company statements:", len(pc), "ties to", round(pc["total_balance_diff"].sum(), 2))

    comp = build_company_summary(docs, pb)
    comp.to_csv(EV / "company_summary.csv", index=False)
    print("company summary:", len(comp))

    sysdf = build_system_summary(pb)
    sysdf.to_csv(EV / "system_summary.csv", index=False)
    print(sysdf.to_string(index=False))

    ic, ics = build_intercompany(pb)
    ic.to_csv(EV / "intercompany_matrix.csv", index=False)
    ics.to_csv(EV / "intercompany_summary.csv", index=False)
    print("intercompany matrix rows:", len(ic), "pairs:", len(ics))

    ds = docs.groupby("status").agg(
        records=("status", "count"),
        amount_pgre=("amount_pgre", "sum"),
        amount_sgc=("amount_sgc", "sum"),
        amount_diff=("amount_diff", "sum"),
        residual_pgre=("residual_pgre", "sum"),
        residual_sgc=("residual_sgc", "sum"),
        residual_diff=("residual_diff", "sum"),
    ).reset_index()
    ds.to_csv(EV / "document_summary.csv", index=False)
    print(ds.round(2).to_string(index=False))

    es = docs[docs["exception_type"] != ""].groupby(["exception_type", "company"]).agg(
        records=("status", "count"),
        amount_pgre=("amount_pgre", "sum"),
        amount_sgc=("amount_sgc", "sum"),
        amount_diff=("amount_diff", "sum"),
        residual_diff=("residual_diff", "sum"),
    ).reset_index()
    es.to_csv(EV / "exceptions_summary.csv", index=False)
    print("exception types:")
    print(docs[docs["exception_type"] != ""].groupby("exception_type").agg(
        records=("status", "count"), amount_pgre=("amount_pgre", "sum"),
        amount_sgc=("amount_sgc", "sum")).round(2).to_string())


if __name__ == "__main__":
    main()
