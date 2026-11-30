"""Match PGRE and SGC AR lines at 31 Oct 2026, unit by unit."""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
EV = ROOT / "evidence"

CODE_RE = re.compile(r"[A-Z0-9]{2,10}/\d{4}/\d{1,6}(?:/\d{1,6})?")


def all_codes(s: str) -> list[str]:
    return CODE_RE.findall(str(s).upper())


def base_code(s: str) -> str:
    c = all_codes(s)
    return c[0] if c else ""


def was_code(s: str) -> str:
    m = re.search(r"WAS\s+([A-Z0-9]{2,10}/\d{4}/\d{1,6}(?:/\d{1,6})?)", str(s).upper())
    return m.group(1) if m else ""


def pnorm(s) -> str:
    if s is None or (isinstance(s, float) and pd.isna(s)):
        return ""
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().upper()
    s = re.sub(r"[^A-Z0-9 ]", " ", s)
    s = re.sub(r"\b(LLC|L L C|FZE|FZCO|OPC|SOLE|PROPRIETORSHIP|EST|ESTABLISHMENT|MR|MRS|MS|STAFF|COMPANY)\b", " ", s)
    return " ".join(s.split())


def load(path: Path) -> list[dict]:
    df = pd.read_csv(path)
    out = []
    for r in df.itertuples(index=False):
        d = r._asdict()
        d["debit"] = round(float(d.get("debit") or 0), 2)
        d["credit"] = round(float(d.get("credit") or 0), 2)
        d["balance"] = round(d["debit"] - d["credit"], 2)
        d["base"] = base_code(d.get("move", ""))
        d["codes"] = all_codes(d.get("move", ""))
        d["was"] = was_code(d.get("move", ""))
        d["pnorm"] = pnorm(d.get("partner"))
        d["date"] = str(d.get("date", ""))[:10]
        d["matched"] = False
        d["pair"] = None
        out.append(d)
    return out


def choose(cands, p):
    """Best candidate: partner match first, then closest date."""
    def score(i):
        s = SGC[i]
        same = 1 if (p["pnorm"] and p["pnorm"] == s["pnorm"]) else 0
        try:
            dd = abs((pd.Timestamp(p["date"]) - pd.Timestamp(s["date"])).days)
        except Exception:
            dd = 9999
        return (-same, dd, i)
    return min(cands, key=score)


def run_pass(name, keyfn, amount_tol=0.0, date_days=None, unique=False, code_overlap=False):
    index = defaultdict(list)
    for i, s in enumerate(SGC):
        if s["matched"]:
            continue
        index[keyfn(s)].append(i)
    n = 0
    for pi, p in enumerate(PGRE):
        if p["matched"]:
            continue
        keys = [keyfn(p)] if not code_overlap else [("C", c) for c in set(p["codes"] + ([p["was"]] if p["was"] else []))]
        cands = []
        for k in keys:
            for si in index.get(k, []):
                s = SGC[si]
                if s["matched"]:
                    continue
                if s["company"] != p["company"]:
                    continue
                if amount_tol == 0:
                    if s["debit"] != p["debit"] or s["credit"] != p["credit"]:
                        continue
                else:
                    if abs(s["debit"] - p["debit"]) + abs(s["credit"] - p["credit"]) > amount_tol:
                        continue
                if date_days is not None:
                    try:
                        if abs((pd.Timestamp(p["date"]) - pd.Timestamp(s["date"])).days) > date_days:
                            continue
                    except Exception:
                        continue
                cands.append(si)
        if not cands:
            continue
        if unique and len(cands) > 1:
            continue
        si = choose(cands, p)
        s = SGC[si]
        p["matched"] = s["matched"] = True
        p["pair"] = s["id"]
        s["pair"] = p["id"]
        p["match"] = name
        s["match"] = name
        n += 1
    print(f"{name:28s} {n:5d}  (PGRE matched {sum(x['matched'] for x in PGRE)})")
    return n


PGRE = load(EV / "ar_lines_pgre_31oct.csv")
SGC = load(EV / "ar_lines_sgc_31oct.csv")

# 1. exact document code and amount
run_pass("exact code+amount", lambda x: (x["company"], x["base"], x["debit"], x["credit"]))
# 2. code overlap (renumbered) and amount
run_pass("code overlap+amount", lambda x: ("C", x["base"]), code_overlap=True)
# 3. exact code, amount within 1.00
run_pass("code+amount<=1", lambda x: (x["company"], x["base"]), amount_tol=1.0)
# 4. exact date, amount, partner
run_pass("date+amount+partner", lambda x: (x["company"], x["date"], x["debit"], x["credit"], x["pnorm"]))
# 5. amount+partner, within 3 days
run_pass("amount+partner 3d", lambda x: (x["company"], x["debit"], x["credit"], x["pnorm"]), date_days=3)
# 6. amount+partner, within 31 days
run_pass("amount+partner 31d", lambda x: (x["company"], x["debit"], x["credit"], x["pnorm"]), date_days=31)
# 7. exact date+amount, unique
run_pass("date+amount unique", lambda x: (x["company"], x["date"], x["debit"], x["credit"]), unique=True)
# 8. amount, within 3 days, unique
run_pass("amount 3d unique", lambda x: (x["company"], x["debit"], x["credit"]), date_days=3, unique=True)
# 9. amount, within 31 days, unique
run_pass("amount 31d unique", lambda x: (x["company"], x["debit"], x["credit"]), date_days=31, unique=True)

# 10. explicit receipt retag mapping
retag = pd.read_csv(EV / "ar_receipt_retag_31oct.csv")
by_sgc = {int(r.sgc_id): int(r.pgre_id) for r in retag.itertuples()}
by_pgre = {int(r.pgre_id): int(r.sgc_id) for r in retag.itertuples()}
n = 0
for p in PGRE:
    if p["matched"]:
        continue
    si = by_pgre.get(int(p["id"]))
    if not si:
        continue
    s = next((x for x in SGC if int(x["id"]) == si), None)
    if s and not s["matched"]:
        p["matched"] = s["matched"] = True
        p["pair"] = s["id"]; s["pair"] = p["id"]
        p["match"] = "receipt retag"; s["match"] = "receipt retag"
        n += 1
print(f"{'receipt retag':28s} {n:5d}  (PGRE matched {sum(x['matched'] for x in PGRE)})")

print("\nUnmatched PGRE", sum(not x["matched"] for x in PGRE), "SGC", sum(not x["matched"] for x in SGC))

# Build pairs
rows = []
for p in PGRE:
    if p["matched"]:
        s = next(x for x in SGC if x["id"] == p["pair"])
        status = "Matched" if (p["debit"] == s["debit"] and p["credit"] == s["credit"]) else "Amount difference"
        rows.append({"status": status, "match": p.get("match", ""), "company": p["company"],
                     "pgre_id": p["id"], "sgc_id": s["id"],
                     "date_pgre": p["date"], "doc_pgre": p["move"], "partner_pgre": p["partner"],
                     "journal_pgre": p["journal"], "label_pgre": p.get("label", ""),
                     "debit_pgre": p["debit"], "credit_pgre": p["credit"], "balance_pgre": p["balance"],
                     "date_sgc": s["date"], "doc_sgc": s["move"], "partner_sgc": s["partner"],
                     "journal_sgc": s["journal"], "label_sgc": s.get("label", ""),
                     "debit_sgc": s["debit"], "credit_sgc": s["credit"], "balance_sgc": s["balance"]})
for s in SGC:
    if not s["matched"]:
        rows.append({"status": "Only SGC", "match": "", "company": s["company"],
                     "pgre_id": "", "sgc_id": s["id"],
                     "date_pgre": "", "doc_pgre": "", "partner_pgre": "",
                     "journal_pgre": "", "label_pgre": "",
                     "debit_pgre": 0, "credit_pgre": 0, "balance_pgre": 0,
                     "date_sgc": s["date"], "doc_sgc": s["move"], "partner_sgc": s["partner"],
                     "journal_sgc": s["journal"], "label_sgc": s.get("label", ""),
                     "debit_sgc": s["debit"], "credit_sgc": s["credit"], "balance_sgc": s["balance"]})
for p in PGRE:
    if not p["matched"]:
        rows.append({"status": "Only PGRE", "match": "", "company": p["company"],
                     "pgre_id": p["id"], "sgc_id": "",
                     "date_pgre": p["date"], "doc_pgre": p["move"], "partner_pgre": p["partner"],
                     "journal_pgre": p["journal"], "label_pgre": p.get("label", ""),
                     "debit_pgre": p["debit"], "credit_pgre": p["credit"], "balance_pgre": p["balance"],
                     "date_sgc": "", "doc_sgc": "", "partner_sgc": "",
                     "journal_sgc": "", "label_sgc": "",
                     "debit_sgc": 0, "credit_sgc": 0, "balance_sgc": 0})

out = pd.DataFrame(rows)
out["debit_diff"] = (out.debit_pgre - out.debit_sgc).round(2)
out["credit_diff"] = (out.credit_pgre - out.credit_sgc).round(2)
out["balance_diff"] = (out.balance_pgre - out.balance_sgc).round(2)
out.to_csv(EV / "ar_line_pairs_31oct.csv", index=False)
print(out.groupby("status").size())
print(out.groupby("company").apply(lambda d: pd.Series({
    "pgre": round(d.balance_pgre.sum(), 2), "sgc": round(d.balance_sgc.sum(), 2),
    "diff": round(d.balance_diff.sum(), 2)}), include_groups=False).to_string())
