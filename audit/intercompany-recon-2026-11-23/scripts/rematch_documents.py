"""Re-match pgre and sgc documents on economic evidence, not document number.

sgc renumbered many documents (and appends a company tag), so matching on the
number alone pairs different bills. This script matches 1:1 per company and
move type, preferring:
    partner + amount + date/ref  (economic identity)
then
    document number + partner + near amount  (same document, edited)
"""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

import pandas as pd

EV = Path(__file__).resolve().parent.parent / "evidence"


def canon_company(s: str) -> str:
    s = str(s or "").upper().replace(" I N V ", " INV ")
    return re.sub(r"\s+", " ", s).strip()


def canon_doc(s: str) -> str:
    s = str(s or "").strip()
    return re.sub(r"\s*\[[A-Z0-9]+\]$", "", s).upper()


def norm_partner(s: str) -> str:
    s = str(s or "").upper().replace("&", " AND ")
    s = re.sub(r"\[SUPERSEDED[^\]]*\]", " ", s)
    s = re.sub(r"[.,'\"()\\/]", " ", s)
    s = re.sub(r"\bI N V\b", "INV", s)
    s = re.sub(r"\bL L C\b", "LLC", s)
    return re.sub(r"\s+", " ", s).strip()


def norm_ref(s: str) -> str:
    s = str(s or "").upper()
    s = re.sub(r"\[[A-Z0-9]+\]", " ", s)
    s = re.sub(r"[^A-Z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def load(system: str) -> pd.DataFrame:
    df = pd.read_csv(EV / f"moves_{system}.csv", dtype=str, keep_default_na=False)
    df["co"] = df["company"].map(canon_company)
    df["doc"] = df["name"].map(canon_doc)
    df["pn"] = df["partner"].map(norm_partner)
    df["rf"] = df["ref"].map(norm_ref)
    for c in ("amount_total", "residual"):
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0).round(2)
    df["dt"] = pd.to_datetime(df["date"], errors="coerce")
    df["row"] = range(len(df))
    return df


def partner_similar(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if a == b:
        return True
    if len(a) >= 8 and len(b) >= 8 and (a in b or b in a):
        return True
    import difflib
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.88


def pair_group(P: pd.DataFrame, S: pd.DataFrame) -> tuple[list[tuple[int, int, str]], list[int], list[int]]:
    from collections import defaultdict

    by_num = defaultdict(set)
    by_partner = defaultdict(set)
    by_amount = defaultdict(set)
    by_ref = defaultdict(set)
    for si, s in S.iterrows():
        by_num[s["doc"]].add(si)
        by_partner[s["pn"]].add(si)
        by_amount[round(s["amount_total"], 2)].add(si)
        if s["rf"]:
            by_ref[s["rf"]].add(si)

    candidates = {}
    for pi, p in P.iterrows():
        cand = set(by_num.get(p["doc"], ())) | set(by_partner.get(p["pn"], ())) | set(by_amount.get(round(p["amount_total"], 2), ()))
        if p["rf"]:
            cand |= by_ref.get(p["rf"], set())
        for si in cand:
            s = S.loc[si]
            same_num = p["doc"] == s["doc"]
            pe = p["pn"] == s["pn"]
            ps = partner_similar(p["pn"], s["pn"])
            adiff = abs(p["amount_total"] - s["amount_total"])
            ae = adiff < 0.011
            amt_pct = adiff / max(abs(p["amount_total"]), abs(s["amount_total"]), 1.0)
            days = abs((s["dt"] - p["dt"]).days) if pd.notna(s["dt"]) and pd.notna(p["dt"]) else 9999
            same_date = days == 0
            same_ref = bool(p["rf"]) and p["rf"] == s["rf"]

            ok = (
                (same_num and same_date and ps)
                or (same_num and same_date and ae)
                or (same_num and pe and days <= 90)
                or (same_num and ps and days <= 90 and amt_pct <= 0.30)
                or (pe and ae and (days <= 90 or same_ref))
                or (ps and ae and same_ref)
                or (ps and ae and days <= 30)
                or (pe and same_date and amt_pct <= 0.30)
            )
            if not ok:
                continue
            score = 0
            score += 50 if same_num else 0
            score += 45 if same_date else (25 if days <= 7 else 12 if days <= 31 else 4 if days <= 90 else 0)
            score += 60 if pe else (40 if ps else 0)
            score += 50 if ae else (15 if amt_pct <= 0.05 else 5 if amt_pct <= 0.30 else 0)
            score += 20 if same_ref else 0
            candidates[(pi, si)] = (score, "number+date" if same_num and same_date else "partner+amount")

    used_p, used_s = set(), set()
    pairs = []
    for (pi, si), (score, reason) in sorted(candidates.items(), key=lambda kv: -kv[1][0]):
        if pi in used_p or si in used_s:
            continue
        used_p.add(pi); used_s.add(si)
        pairs.append((pi, si, reason))

    only_p = [i for i in P.index if i not in used_p]
    only_s = [i for i in S.index if i not in used_s]
    return pairs, only_p, only_s


def main() -> None:
    P, S = load("pgre"), load("sgc")
    all_pairs, all_only_p, all_only_s = [], [], []
    for (co, mtype), Pg in P.groupby(["co", "move_type"]):
        Sg = S[(S["co"] == co) & (S["move_type"] == mtype)]
        if Sg.empty:
            all_only_p.extend(Pg.index.tolist())
            continue
        pairs, only_p, only_s = pair_group(Pg, Sg)
        all_pairs.extend(pairs)
        all_only_p.extend(only_p)
        all_only_s.extend(only_s)
    # sgc groups with no pgre counterpart
    p_groups = set(zip(P["co"], P["move_type"]))
    for i, s in S.iterrows():
        if (s["co"], s["move_type"]) not in p_groups:
            all_only_s.append(i)

    rows = []
    for pi, si, reason in all_pairs:
        p, s = P.loc[pi], S.loc[si]
        amt_diff = round(s["amount_total"] - p["amount_total"], 2)
        res_diff = round(s["residual"] - p["residual"], 2)
        if abs(amt_diff) < 0.005 and abs(res_diff) < 0.005:
            status = "MATCHED"
        elif abs(amt_diff) >= 0.005 and abs(res_diff) < 0.005:
            status = "AMOUNT_DIFF"
        elif abs(amt_diff) < 0.005 and abs(res_diff) >= 0.005:
            status = "PAYMENT_DIFF"
        else:
            status = "AMOUNT_AND_PAYMENT_DIFF"
        if p["doc"] != s["doc"] and status == "MATCHED":
            status = "RENUMBERED"
        rows.append({
            "company": p["co"], "move_type": p["move_type"], "doc_pgre": p["name"], "doc_sgc": s["name"],
            "partner_pgre": p["partner"], "partner_sgc": s["partner"],
            "date_pgre": p["date"], "date_sgc": s["date"],
            "amount_pgre": p["amount_total"], "amount_sgc": s["amount_total"], "amount_diff": amt_diff,
            "residual_pgre": p["residual"], "residual_sgc": s["residual"], "residual_diff": res_diff,
            "state_pgre": p["payment_state"], "state_sgc": s["payment_state"],
            "ref_pgre": p["ref"], "ref_sgc": s["ref"],
            "status": status, "match_reason": reason, "note": "",
        })
    for pi in all_only_p:
        p = P.loc[pi]
        rows.append({
            "company": p["co"], "move_type": p["move_type"], "doc_pgre": p["name"], "doc_sgc": "",
            "partner_pgre": p["partner"], "partner_sgc": "", "date_pgre": p["date"], "date_sgc": "",
            "amount_pgre": p["amount_total"], "amount_sgc": 0.0, "amount_diff": -p["amount_total"],
            "residual_pgre": p["residual"], "residual_sgc": 0.0, "residual_diff": -p["residual"],
            "state_pgre": p["payment_state"], "state_sgc": "", "ref_pgre": p["ref"], "ref_sgc": "",
            "status": "ONLY_PGRE", "match_reason": "", "note": "",
        })
    for si in all_only_s:
        s = S.loc[si]
        rows.append({
            "company": s["co"], "move_type": s["move_type"], "doc_pgre": "", "doc_sgc": s["name"],
            "partner_pgre": "", "partner_sgc": s["partner"], "date_pgre": "", "date_sgc": s["date"],
            "amount_pgre": 0.0, "amount_sgc": s["amount_total"], "amount_diff": s["amount_total"],
            "residual_pgre": 0.0, "residual_sgc": s["residual"], "residual_diff": s["residual"],
            "state_pgre": "", "state_sgc": s["payment_state"], "ref_pgre": "", "ref_sgc": s["ref"],
            "status": "ONLY_SGC", "match_reason": "", "note": "",
        })

    df = pd.DataFrame(rows).sort_values(["company", "move_type", "doc_pgre", "doc_sgc"])
    df.to_csv(EV / "recon_documents_v2.csv", index=False)
    print("matched pairs:", len(all_pairs), "| only pgre:", len(all_only_p), "| only sgc:", len(all_only_s))
    print(df["status"].value_counts().to_string())
    print(df.groupby("status")[["amount_pgre", "amount_sgc", "amount_diff", "residual_diff"]].sum().round(2).to_string())


if __name__ == "__main__":
    main()
