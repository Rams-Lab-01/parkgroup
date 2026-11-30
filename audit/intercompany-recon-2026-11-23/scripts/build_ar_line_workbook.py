"""Build the unit-wise PGRE vs SGC AR line comparison workbook."""
from __future__ import annotations

import numbers
import re
import unicodedata
from datetime import datetime
from pathlib import Path

import pandas as pd
import xlsxwriter

ROOT = Path(__file__).resolve().parent.parent
EV = ROOT / "evidence"
OUT = ROOT / "deliverables"
OUT.mkdir(exist_ok=True)

UNITS = [
    ("AIWA REAL ESTATE DEVELOPMENT LLC", "AIWA", "#1F4E79"),
    ("PARK GROUP INVESTMENT LLC", "PGI", "#1F4E79"),
    ("PARK HOMES INTERNATIONAL REAL ESTATE LLC", "PHI", "#1F4E79"),
    ("PARK INV PROPERTIES LLC", "PINV", "#1F4E79"),
    ("PARK REAL ESTATE DEVELOPMENT LLC OPC", "PRED", "#1F4E79"),
    ("PARK RESIDENCY REAL ESTATE DEVELOPMENT LLC", "PRES", "#1F4E79"),
    ("PBR REAL ESTATE DEVELOPMENT LLC OPC", "PBR", "#1F4E79"),
]
UNIT_ORDER = {u: i for i, (u, _, _) in enumerate(UNITS)}
SHORT = {u: s for u, s, _ in UNITS}
STATUS_ORDER = {"Matched": 0, "Amount difference": 1, "Only PGRE": 2, "Only SGC": 3}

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
PROJECT_DISPLAY = {"BR1": "BR1", "BR2": "BR2", "RES": "RES", "GOLF": "GOLF",
                   "ACT1": "ACT1", "ACT2": "ACT2", "GLAM": "GLAM", "": "Unassigned"}

C_PGRE_DARK = "#1F4E79"
C_PGRE_LIGHT = "#DDEBF7"
C_PGRE_MID = "#BDD7EE"
C_SGC_DARK = "#C65911"
C_SGC_LIGHT = "#FCE4D6"
C_SGC_MID = "#F8CBAD"
C_GREEN = "#C6EFCE"
C_GREEN_DARK = "#006100"
C_YELLOW = "#FFEB9C"
C_YELLOW_DARK = "#9C6500"
C_PURPLE_DARK = "#7030A0"
C_PURPLE_LIGHT = "#E4DFEC"
C_GREY = "#F2F2F2"
C_GREY_DARK = "#595959"
C_RED = "#C00000"
C_WHITE = "#FFFFFF"
C_BORDER = "#D9D9D9"
C_TEAL_DARK = "#0F6B6B"
C_TEAL_LIGHT = "#D9F2F2"

NUM = '#,##0.00;[Red]-#,##0.00;"-"'
INT = "0"
PCT = "0.0%"

CODE_RE = re.compile(r"[A-Z0-9]{2,10}/\d{4}/\d{1,6}(?:/\d{1,6})?")

MATCH_LABEL = {
    "exact code+amount": "Document code + exact amount",
    "code overlap+amount": "Renumbered document + amount",
    "code+amount<=1": "Document code + amount within 1.00",
    "date+amount+partner": "Same date + amount + partner",
    "amount+partner 3d": "Amount + partner, within 3 days",
    "amount+partner 31d": "Amount + partner, within 31 days",
    "date+amount unique": "Same date + amount (unique)",
    "amount 3d unique": "Amount, within 3 days (unique)",
    "amount 31d unique": "Amount, within 31 days (unique)",
    "receipt retag": "Receipt retag list",
}


def all_codes(s) -> list[str]:
    return CODE_RE.findall(str(s).upper())


def base_code(s) -> str:
    c = all_codes(s)
    return c[0] if c else ""


def pnorm(s) -> str:
    if s is None or (isinstance(s, float) and pd.isna(s)):
        return ""
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().upper()
    s = re.sub(r"[^A-Z0-9 ]", " ", s)
    s = re.sub(r"\b(LLC|L L C|FZE|FZCO|OPC|SOLE|PROPRIETORSHIP|EST|ESTABLISHMENT|MR|MRS|MS|STAFF|COMPANY)\b", " ", s)
    return " ".join(s.split())


def id_str(v) -> str:
    return "" if pd.isna(v) else str(int(v))


def unit_label(short: str, full: str) -> str:
    return full if full.upper().startswith(short.upper()) else f"{short}  |  {full}"


def unit_title(short: str, full: str) -> str:
    return full if full.upper().startswith(short.upper()) else f"{short} — {full}"


def write_cells(ws, row, values, formats):
    for col, (val, fmt) in enumerate(zip(values, formats)):
        if isinstance(val, bool):
            ws.write_boolean(row, col, val, fmt)
        elif isinstance(val, numbers.Number) and not pd.isna(val):
            ws.write_number(row, col, float(val), fmt)
        elif val is None or (isinstance(val, float) and pd.isna(val)) or val == "":
            ws.write_blank(row, col, None, fmt)
        else:
            ws.write_string(row, col, str(val), fmt)


def main():
    pairs = pd.read_csv(EV / "ar_line_pairs_31oct_projects.csv", dtype={"pgre_id": "Int64", "sgc_id": "Int64"})
    ps = pd.read_csv(EV / "project_summary_31oct.csv")
    cov = pd.read_csv(EV / "project_coverage.csv")
    odoo_bot = pd.read_csv(EV / "odoo_bot_repost_bridge.csv")
    pgre = pd.read_csv(EV / "ar_lines_pgre_31oct.csv")
    sgc = pd.read_csv(EV / "ar_lines_sgc_31oct.csv")
    ps["project_code"] = ps["project_code"].fillna("")
    ps["project"] = ps["project"].fillna("Unassigned")
    ps["residual"] = ps["residual"].fillna(0)
    pairs["project_common"] = pairs["project_common"].fillna("Unassigned")
    pairs["project_flag"] = pairs["project_flag"].fillna("Unassigned")
    pairs["project_order"] = pairs["project_order"].fillna(99).astype(int)
    if "note" not in pairs.columns:
        retag = pd.read_csv(EV / "ar_receipt_retag_31oct.csv")
        pgre_codes = {base_code(x) for x in pgre["move"]}
        sgc_codes = {base_code(x) for x in sgc["move"]}
        sgc_matched_codes = {base_code(x) for x in pairs.loc[pairs["sgc_id"].notna(), "doc_sgc"]}
        retag_by_sgc = {int(r.sgc_id): r.pgre_move for r in retag.itertuples()}
        notes = []
        for r in pairs.itertuples():
            if r.status == "Matched":
                notes.append(MATCH_LABEL.get(r.match, r.match))
            elif r.status == "Amount difference":
                notes.append(f"Amount differs: debit diff {r.debit_diff:,.2f}, credit diff {r.credit_diff:,.2f}.")
            elif r.status == "Only PGRE":
                code = base_code(r.doc_pgre)
                notes.append("SGC has the same document code but the line is unmatched." if code in sgc_codes else "No SGC line with this document code.")
            else:
                code = base_code(r.doc_sgc)
                if code in sgc_matched_codes:
                    txt = "SGC duplicate: this document code is already matched."
                elif code in pgre_codes:
                    txt = "PGRE has the same document code but the line is unmatched."
                else:
                    txt = "No PGRE line with this document code."
                if not pd.isna(r.sgc_id) and int(r.sgc_id) in retag_by_sgc:
                    txt = f"Receipt retag: PGRE {retag_by_sgc[int(r.sgc_id)]}. " + txt
                notes.append(txt)
        pairs["note"] = notes
    pgre = pd.read_csv(EV / "ar_lines_pgre_31oct.csv")
    sgc = pd.read_csv(EV / "ar_lines_sgc_31oct.csv")
    jv = pd.read_csv(EV / "ar_fix_jv_lines.csv")
    fix = pd.read_csv(EV / "ar_fix_before_after_31oct.csv")
    posted = pd.read_csv(EV / "ar_fix_posted_jvs.csv")

    pairs["company"] = pairs["company"].astype(str)
    pairs["status"] = pairs["status"].astype(str)
    for c in ("debit_pgre", "credit_pgre", "balance_pgre", "debit_sgc", "credit_sgc", "balance_sgc",
              "debit_diff", "credit_diff", "balance_diff"):
        pairs[c] = pairs[c].fillna(0).round(2)
    pairs["date_sort"] = pd.to_datetime(pairs["date_pgre"].where(pairs["status"] != "Only SGC", pairs["date_sgc"]),
                                        errors="coerce").fillna(pd.Timestamp("2099-12-31"))
    pairs["absbal"] = pairs[["balance_pgre", "balance_sgc"]].abs().max(axis=1)
    pairs["unit_order"] = pairs["company"].map(UNIT_ORDER).fillna(99).astype(int)
    pairs["status_order"] = pairs["status"].map(STATUS_ORDER).fillna(9).astype(int)

    # ---------------------------------------------------------------- notes
    pgre_codes = {base_code(x) for x in pgre["move"]}
    sgc_codes = {base_code(x) for x in sgc["move"]}
    pgre_matched_codes = {base_code(x) for x in pairs.loc[pairs["pgre_id"].notna(), "doc_pgre"]}
    sgc_matched_codes = {base_code(x) for x in pairs.loc[pairs["sgc_id"].notna(), "doc_sgc"]}
    retag = pd.read_csv(EV / "ar_receipt_retag_31oct.csv")
    retag_by_sgc = {int(r.sgc_id): r.pgre_move for r in retag.itertuples()}

    only_p = pairs[pairs["status"] == "Only PGRE"].copy()
    only_s = pairs[pairs["status"] == "Only SGC"].copy()
    only_p["pnorm"] = only_p["partner_pgre"].map(pnorm)
    only_s["pnorm"] = only_s["partner_sgc"].map(pnorm)
    only_p["dt"] = pd.to_datetime(only_p["date_pgre"], errors="coerce")
    only_s["dt"] = pd.to_datetime(only_s["date_sgc"], errors="coerce")

    counterpart_p = {}
    for ip, rp in only_p.iterrows():
        best = None
        for is_, rs in only_s[only_s["company"] == rp["company"]].iterrows():
            if not rp["pnorm"] or rp["pnorm"] != rs["pnorm"]:
                continue
            if pd.isna(rp["dt"]) or pd.isna(rs["dt"]):
                continue
            dd = abs((rp["dt"] - rs["dt"]).days)
            if dd > 7:
                continue
            diff = abs(rp["balance_pgre"] - rs["balance_sgc"])
            if diff > max(100.0, 0.01 * abs(rp["balance_pgre"])):
                continue
            key = (dd, diff)
            if best is None or key < best[0]:
                best = (key, is_, rs)
        if best:
            counterpart_p[ip] = best[1:]

    counterpart_s = {}
    for is_, rs in only_s.iterrows():
        best = None
        for ip, rp in only_p[only_p["company"] == rs["company"]].iterrows():
            if not rs["pnorm"] or rs["pnorm"] != rp["pnorm"]:
                continue
            if pd.isna(rp["dt"]) or pd.isna(rs["dt"]):
                continue
            dd = abs((rp["dt"] - rs["dt"]).days)
            if dd > 7:
                continue
            diff = abs(rp["balance_pgre"] - rs["balance_sgc"])
            if diff > max(100.0, 0.01 * abs(rs["balance_sgc"])):
                continue
            key = (dd, diff)
            if best is None or key < best[0]:
                best = (key, ip, rp)
        if best:
            counterpart_s[is_] = best[1:]

    def counterpart_text(doc, date, amount, side):
        try:
            dt = pd.Timestamp(date).strftime("%Y-%m-%d")
        except Exception:
            dt = str(date)
        return f" Possible {side} counterpart: {doc} ({dt}, diff {amount:,.2f})."

    notes = []
    for idx, r in pairs.iterrows():
        if r["status"] == "Matched":
            notes.append(MATCH_LABEL.get(r["match"], r["match"]))
            continue
        if r["status"] == "Amount difference":
            notes.append(f"Amount differs: debit diff {r['debit_diff']:,.2f}, credit diff {r['credit_diff']:,.2f}.")
            continue
        if r["status"] == "Only PGRE":
            code = base_code(r["doc_pgre"])
            txt = "SGC has the same document code but the line is unmatched." if code in sgc_codes else "No SGC line with this document code."
            if idx in counterpart_p:
                is_, rs = counterpart_p[idx]
                txt += counterpart_text(rs["doc_sgc"], rs["date_sgc"], abs(r["balance_pgre"] - rs["balance_sgc"]), "SGC")
            notes.append(txt)
            continue
        code = base_code(r["doc_sgc"])
        if code in sgc_matched_codes:
            txt = "SGC duplicate: this document code is already matched."
        elif code in pgre_codes:
            txt = "PGRE has the same document code but the line is unmatched."
        else:
            txt = "No PGRE line with this document code."
        rid = r["sgc_id"]
        if not pd.isna(rid) and int(rid) in retag_by_sgc:
            txt = f"Receipt retag: PGRE {retag_by_sgc[int(rid)]}. " + txt
        if idx in counterpart_s:
            ip, rp = counterpart_s[idx]
            txt += counterpart_text(rp["doc_pgre"], rp["date_pgre"], abs(rp["balance_pgre"] - r["balance_sgc"]), "PGRE")
        notes.append(txt)
    pairs["note"] = notes

    # ---------------------------------------------------------------- summary
    summary = []
    for full, short, _ in UNITS:
        d = pairs[pairs["company"] == full]
        pgre_cnt = int(d["pgre_id"].notna().sum())
        sgc_cnt = int(d["sgc_id"].notna().sum())
        matched = int((d["status"] == "Matched").sum())
        jvd = jv[jv["company"] == full]
        correction = round(jvd["balance"].sum(), 2)
        pgre_bal = round(d["balance_pgre"].sum(), 2)
        sgc_bal = round(d["balance_sgc"].sum(), 2)
        summary.append({
            "full": full, "short": short,
            "pgre_debit": round(d["debit_pgre"].sum(), 2),
            "pgre_credit": round(d["credit_pgre"].sum(), 2),
            "pgre_balance": pgre_bal,
            "sgc_debit": round(d["debit_sgc"].sum(), 2),
            "sgc_credit": round(d["credit_sgc"].sum(), 2),
            "sgc_balance": sgc_bal,
            "difference": round(pgre_bal - sgc_bal, 2),
            "correction": correction,
            "sgc_after": round(sgc_bal + correction, 2),
            "residual": round(pgre_bal - (sgc_bal + correction), 2),
            "pgre_lines": pgre_cnt, "sgc_lines": sgc_cnt, "matched": matched,
            "only_pgre": int((d["status"] == "Only PGRE").sum()),
            "only_sgc": int((d["status"] == "Only SGC").sum()),
            "match_pct": matched / pgre_cnt if pgre_cnt else 0,
        })
    sm = pd.DataFrame(summary)
    totals = {
        "pgre_debit": round(sm["pgre_debit"].sum(), 2),
        "pgre_credit": round(sm["pgre_credit"].sum(), 2),
        "pgre_balance": round(sm["pgre_balance"].sum(), 2),
        "sgc_debit": round(sm["sgc_debit"].sum(), 2),
        "sgc_credit": round(sm["sgc_credit"].sum(), 2),
        "sgc_balance": round(sm["sgc_balance"].sum(), 2),
        "difference": round(sm["difference"].sum(), 2),
        "correction": round(sm["correction"].sum(), 2),
        "sgc_after": round(sm["sgc_after"].sum(), 2),
        "residual": round(sm["residual"].sum(), 2),
        "pgre_lines": int(sm["pgre_lines"].sum()), "sgc_lines": int(sm["sgc_lines"].sum()),
        "matched": int(sm["matched"].sum()), "only_pgre": int(sm["only_pgre"].sum()),
        "only_sgc": int(sm["only_sgc"].sum()),
    }
    totals["match_pct"] = totals["matched"] / totals["pgre_lines"] if totals["pgre_lines"] else 0
    bridge_total = round(odoo_bot["balance"].sum(), 2)
    current_sgc_total = round(totals["sgc_after"] + bridge_total, 2)
    freeze_ts = datetime.now().strftime("%d %b %Y %H:%M")

    print(sm[["short", "pgre_balance", "sgc_balance", "difference", "correction", "residual",
              "pgre_lines", "sgc_lines", "matched", "only_pgre", "only_sgc"]].to_string(index=False))
    print("TOTAL", totals)

    # ---------------------------------------------------------------- workbook
    path = OUT / "PGRE_vs_SGC_AR_Line_Comparison_31Oct2026.xlsx"
    wb = xlsxwriter.Workbook(str(path), {"nan_inf_to_errors": True})
    wb.set_properties({
        "title": "PGRE vs SGC Park Group AR line comparison at 31 October 2026",
        "subject": "Unit-wise accounts receivable line comparison with debit, credit and balance",
        "author": "Park Group audit",
        "company": "Park Group",
        "comments": "PGRE (Odoo 18) vs SGC (Odoo 19), cut-off 31 October 2026. Correction JV AR-MIG-2026-10-31 applied.",
    })

    def F(**kw):
        base = {"font_name": "Calibri", "font_size": 8, "valign": "vcenter"}
        base.update(kw)
        return wb.add_format(base)

    fmt = {}
    fmt["title"] = F(bold=True, font_size=16, font_color=C_WHITE, bg_color=C_PGRE_DARK, align="left", border=0)
    fmt["subtitle"] = F(italic=True, font_size=9, font_color=C_GREY_DARK, bg_color=C_GREY, align="left", border=0)
    fmt["section"] = F(bold=True, font_size=10, font_color=C_WHITE, bg_color="#404040", align="left")
    fmt["group_pgre"] = F(bold=True, font_size=9, font_color=C_WHITE, bg_color=C_PGRE_DARK, align="center", border=1, border_color=C_WHITE)
    fmt["group_sgc"] = F(bold=True, font_size=9, font_color=C_WHITE, bg_color=C_SGC_DARK, align="center", border=1, border_color=C_WHITE)
    fmt["group_diff"] = F(bold=True, font_size=9, font_color=C_WHITE, bg_color="#404040", align="center", border=1, border_color=C_WHITE)
    fmt["group_grey"] = F(bold=True, font_size=9, font_color=C_WHITE, bg_color=C_GREY_DARK, align="center", border=1, border_color=C_WHITE)
    fmt["head_pgre"] = F(bold=True, font_size=8, font_color=C_WHITE, bg_color=C_PGRE_DARK, align="center", text_wrap=True, border=1, border_color=C_WHITE)
    fmt["head_sgc"] = F(bold=True, font_size=8, font_color=C_WHITE, bg_color=C_SGC_DARK, align="center", text_wrap=True, border=1, border_color=C_WHITE)
    fmt["head_grey"] = F(bold=True, font_size=8, font_color=C_WHITE, bg_color=C_GREY_DARK, align="center", text_wrap=True, border=1, border_color=C_WHITE)
    fmt["pgre_txt"] = F(bg_color=C_PGRE_LIGHT, border=1, border_color=C_BORDER)
    fmt["pgre_txt_c"] = F(bg_color=C_PGRE_LIGHT, border=1, border_color=C_BORDER, align="center")
    fmt["pgre_num"] = F(bg_color=C_PGRE_LIGHT, border=1, border_color=C_BORDER, num_format=NUM, align="right")
    fmt["sgc_txt"] = F(bg_color=C_SGC_LIGHT, border=1, border_color=C_BORDER)
    fmt["sgc_txt_c"] = F(bg_color=C_SGC_LIGHT, border=1, border_color=C_BORDER, align="center")
    fmt["sgc_num"] = F(bg_color=C_SGC_LIGHT, border=1, border_color=C_BORDER, num_format=NUM, align="right")
    fmt["miss_txt"] = F(bg_color=C_GREY, font_color="#A6A6A6", border=1, border_color=C_BORDER)
    fmt["miss_txt_c"] = F(bg_color=C_GREY, font_color="#A6A6A6", border=1, border_color=C_BORDER, align="center")
    fmt["miss_num"] = F(bg_color=C_GREY, font_color="#A6A6A6", border=1, border_color=C_BORDER, num_format=NUM, align="right")
    fmt["diff_num"] = F(border=1, border_color=C_BORDER, num_format=NUM, align="right")
    fmt["diff_num_red"] = F(border=1, border_color=C_BORDER, num_format=NUM, align="right", font_color=C_RED, bold=True)
    fmt["diff_num_red_bg"] = F(border=1, border_color=C_BORDER, num_format=NUM, align="right", font_color=C_RED, bold=True, bg_color=C_YELLOW)
    fmt["white_txt"] = F(border=1, border_color=C_BORDER)
    fmt["white_txt_c"] = F(border=1, border_color=C_BORDER, align="center")
    fmt["white_int"] = F(border=1, border_color=C_BORDER, num_format=INT, align="center")
    fmt["note"] = F(border=1, border_color=C_BORDER, font_color="#404040")
    fmt["status_match"] = F(bg_color=C_GREEN, font_color=C_GREEN_DARK, bold=True, border=1, border_color=C_BORDER, align="center")
    fmt["status_pgre"] = F(bg_color=C_PGRE_MID, font_color=C_PGRE_DARK, bold=True, border=1, border_color=C_BORDER, align="center")
    fmt["status_sgc"] = F(bg_color=C_SGC_MID, font_color=C_SGC_DARK, bold=True, border=1, border_color=C_BORDER, align="center")
    fmt["status_amount"] = F(bg_color=C_YELLOW, font_color=C_YELLOW_DARK, bold=True, border=1, border_color=C_BORDER, align="center")
    fmt["status_unassigned"] = F(bg_color=C_GREY, font_color="#7F7F7F", bold=True, border=1, border_color=C_BORDER, align="center")
    fmt["total_label"] = F(bold=True, bg_color="#D9D9D9", border=1, border_color="#BFBFBF", top=2)
    fmt["total_pgre"] = F(bold=True, bg_color=C_PGRE_MID, border=1, border_color="#BFBFBF", num_format=NUM, align="right", top=2)
    fmt["total_sgc"] = F(bold=True, bg_color=C_SGC_MID, border=1, border_color="#BFBFBF", num_format=NUM, align="right", top=2)
    fmt["total_diff"] = F(bold=True, bg_color="#D9D9D9", border=1, border_color="#BFBFBF", num_format=NUM, align="right", top=2)
    fmt["total_int"] = F(bold=True, bg_color="#D9D9D9", border=1, border_color="#BFBFBF", num_format=INT, align="center", top=2)
    fmt["total_pct"] = F(bold=True, bg_color="#D9D9D9", border=1, border_color="#BFBFBF", num_format=PCT, align="center", top=2)
    fmt["purple_head"] = F(bold=True, font_size=9, font_color=C_WHITE, bg_color=C_PURPLE_DARK, align="center", text_wrap=True, border=1, border_color=C_WHITE)
    fmt["group_purple"] = F(bold=True, font_size=9, font_color=C_WHITE, bg_color=C_PURPLE_DARK, align="center", border=1, border_color=C_WHITE)
    fmt["white_num"] = F(border=1, border_color=C_BORDER, num_format=NUM, align="right")
    fmt["purple_txt_c"] = F(bg_color=C_PURPLE_LIGHT, border=1, border_color=C_BORDER, align="center")
    fmt["purple_txt"] = F(bg_color=C_PURPLE_LIGHT, border=1, border_color=C_BORDER)
    fmt["purple_num"] = F(bg_color=C_PURPLE_LIGHT, border=1, border_color=C_BORDER, num_format=NUM, align="right")
    fmt["label"] = F(bold=True, bg_color=C_GREY, border=1, border_color=C_BORDER)
    fmt["value_pgre"] = F(bold=True, bg_color=C_PGRE_LIGHT, border=1, border_color=C_BORDER, num_format=NUM, align="right")
    fmt["value_sgc"] = F(bold=True, bg_color=C_SGC_LIGHT, border=1, border_color=C_BORDER, num_format=NUM, align="right")
    fmt["value_diff"] = F(bold=True, bg_color=C_YELLOW, border=1, border_color=C_BORDER, num_format=NUM, align="right", font_color=C_RED)
    fmt["value_corr"] = F(bold=True, bg_color=C_PURPLE_LIGHT, border=1, border_color=C_BORDER, num_format=NUM, align="right", font_color=C_PURPLE_DARK)
    fmt["value_resid"] = F(bold=True, bg_color=C_GREEN, border=1, border_color=C_BORDER, num_format=NUM, align="right", font_color=C_GREEN_DARK)
    fmt["title_sgc"] = F(bold=True, font_size=16, font_color=C_WHITE, bg_color=C_SGC_DARK, align="left", border=0)
    fmt["title_purple"] = F(bold=True, font_size=16, font_color=C_WHITE, bg_color=C_PURPLE_DARK, align="left", border=0)
    fmt["title_red"] = F(bold=True, font_size=16, font_color=C_WHITE, bg_color="#C00000", align="left", border=0)
    fmt["title_odoo"] = F(bold=True, font_size=16, font_color=C_WHITE, bg_color=C_TEAL_DARK, align="left", border=0)
    fmt["odoo_head"] = F(bold=True, font_size=9, font_color=C_WHITE, bg_color=C_TEAL_DARK, align="center", text_wrap=True, border=1, border_color=C_WHITE)
    fmt["odoo_txt"] = F(bg_color=C_TEAL_LIGHT, border=1, border_color=C_BORDER)
    fmt["odoo_txt_c"] = F(bg_color=C_TEAL_LIGHT, border=1, border_color=C_BORDER, align="center")
    fmt["odoo_num"] = F(bg_color=C_TEAL_LIGHT, border=1, border_color=C_BORDER, num_format=NUM, align="right")
    fmt["head_dark"] = F(bold=True, font_size=9, font_color=C_WHITE, bg_color="#404040", align="center", text_wrap=True, border=1, border_color=C_WHITE)
    fmt["head_purple"] = F(bold=True, font_size=9, font_color=C_WHITE, bg_color=C_PURPLE_DARK, align="center", text_wrap=True, border=1, border_color=C_WHITE)
    fmt["head_project"] = F(bold=True, font_size=8, font_color=C_WHITE, bg_color=C_GREY_DARK, align="center", text_wrap=True, border=1, border_color=C_WHITE)
    fmt["matrix_unit"] = F(bold=True, bg_color=C_GREY, border=1, border_color=C_BORDER)
    fmt["matrix_diff"] = F(border=1, border_color=C_BORDER, num_format=NUM, align="right")
    fmt["matrix_pgre"] = F(border=1, border_color=C_BORDER, num_format=NUM, align="right", bg_color=C_PGRE_LIGHT)
    fmt["matrix_sgc"] = F(border=1, border_color=C_BORDER, num_format=NUM, align="right", bg_color=C_SGC_LIGHT)
    fmt["matrix_total"] = F(bold=True, bg_color="#D9D9D9", border=1, border_color="#BFBFBF", num_format=NUM, align="right")

    def sheet_title(ws, title, subtitle, ncols, title_fmt=None):
        ws.merge_range(0, 0, 0, ncols - 1, title, title_fmt or fmt["title"])
        ws.set_row(0, 26)
        ws.merge_range(1, 0, 1, ncols - 1, subtitle, fmt["subtitle"])
        ws.set_row(1, 17)
        ws.hide_gridlines(2)
        ws.set_landscape()
        ws.set_paper(9)
        ws.set_margins(0.3, 0.3, 0.4, 0.4)

    def page(ws, last_row, last_col, repeat=7):
        ws.fit_to_pages(1, 0)
        ws.repeat_rows(0, repeat)
        ws.set_footer("&LPGRE vs SGC AR line comparison, 31 Oct 2026&RPage &P of &N")

    # ---------------------------------------------------------------- Read Me
    ws = wb.add_worksheet("Read Me")
    ws.set_tab_color("#7F7F7F")
    sheet_title(ws,
                "PGRE vs SGC Park Group — Accounts Receivable line comparison",
                "Unit-wise comparison at 31 October 2026 | Amounts in AED | Debit, credit and balance", 8)
    ws.set_column("A:A", 20)
    ws.set_column("B:H", 18)

    text = F(font_size=9, text_wrap=True, valign="top", border=0)
    small = F(font_size=8, text_wrap=True, valign="top", border=0, font_color=C_GREY_DARK)
    ws.merge_range(3, 0, 3, 7, "What this workbook is", fmt["section"])
    ws.merge_range(4, 0, 5, 7,
                   "Every posted customer receivable line in PGRE (pgre.odoo.com, Odoo 18) and SGC "
                   "(parkgroup.sgctech.ai, database sgc_mt_parkgroup, Odoo 19) up to 31 October 2026. "
                   "Lines are matched one to one and shown side by side, unit by unit, with debit, credit, "
                   "line balance and the difference. The same lines are also shown as full ledgers with a "
                   "running balance per unit.", text)
    ws.set_row(4, 46)

    ws.merge_range(7, 0, 7, 7, "Colour key: which database owns the value", fmt["section"])
    legend = [
        ("PGRE", C_PGRE_DARK, C_WHITE, "Blue columns and the blue status mean the value is from PGRE (pgre.odoo.com)."),
        ("SGC", C_SGC_DARK, C_WHITE, "Orange columns and the orange status mean the value is from SGC Park Group (parkgroup.sgctech.ai)."),
        ("Matched", C_GREEN, C_GREEN_DARK, "Green status: the PGRE line and the SGC line are the same transaction and the amounts agree."),
        ("Only PGRE", C_PGRE_MID, C_PGRE_DARK, "Blue status: the line exists in PGRE but no matching SGC line was found."),
        ("Only SGC", C_SGC_MID, C_SGC_DARK, "Orange status: the line exists in SGC but no matching PGRE line was found."),
        ("Difference", C_YELLOW, C_YELLOW_DARK, "Yellow status and red numbers: the amounts differ, or the line is one-sided."),
        ("Correction", C_PURPLE_LIGHT, C_PURPLE_DARK, "Purple: the seven 31 October 2026 correction journals (AR-MIG-2026-10-31)."),
        ("Residual", C_GREEN, C_GREEN_DARK, "Green residual of 0.00 means SGC after correction equals PGRE exactly."),
    ]
    r = 8
    for label, bg, fg, desc in legend:
        ws.write_string(r, 0, label, F(bold=True, bg_color=bg, font_color=fg, border=1, border_color=C_WHITE, align="center"))
        ws.merge_range(r, 1, r, 7, desc, F(font_size=8, valign="center", border=1, border_color=C_BORDER, text_wrap=True))
        ws.set_row(r, 28)
        r += 1

    ws.merge_range(17, 0, 17, 7, "Status definitions", fmt["section"])
    status_text = [
        ("Matched", "Same document code and amount, or same date, amount and partner. The line is aligned on both sides."),
        ("Amount difference", "Same document or partner, but the debit or credit differs. The difference is in the red columns."),
        ("Only PGRE", "The line is in PGRE but not in SGC. The SGC side is grey and blank."),
        ("Only SGC", "The line is in SGC but not in PGRE. The PGRE side is grey and blank. Many are duplicates or unallocated receipts."),
    ]
    r = 18
    for label, desc in status_text:
        ws.write_string(r, 0, label, fmt["label"])
        ws.merge_range(r, 1, r, 7, desc, F(font_size=8, valign="center", border=1, border_color=C_BORDER, text_wrap=True))
        ws.set_row(r, 24)
        r += 1

    ws.merge_range(23, 0, 23, 7, "How the lines were matched", fmt["section"])
    ws.merge_range(24, 0, 27, 7,
                   "A sequence of passes, strongest first: exact document code and amount; renumbered document and amount; "
                   "document code with amount within 1.00; same date, amount and partner; amount and partner within "
                   f"3 and 31 days; same date and amount where the candidate is unique; amount within 3 and 31 days "
                   f"where the candidate is unique. {totals['matched']:,} of {totals['pgre_lines']:,} PGRE lines "
                   f"matched ({totals['match_pct']:.1%}). The unmatched lines are the difference: "
                   f"{totals['only_pgre']:,} PGRE only and {totals['only_sgc']:,} SGC only.", text)
    ws.set_row(24, 52)

    ws.merge_range(29, 0, 29, 7, "Important: the correction journal", fmt["section"])
    ws.merge_range(30, 0, 33, 7,
                   "The SGC figures in the line sheets are the raw ledger before correction. The SGC Ledger includes the correction lines. "
                   "Seven journals dated 31 October 2026 and posted on 23 November 2026 (reference AR-MIG-2026-10-31) "
                   f"move SGC to PGRE: net {totals['correction']:,.2f}. The Summary sheet shows SGC before, the "
                   "correction, SGC after and the residual. The SGC Ledger includes the correction lines in purple, so "
                   "its final running balance per unit equals PGRE. No bank or cash account was touched.", text)
    ws.set_row(30, 52)

    ws.merge_range(35, 0, 35, 7, "Sources and cut-off", fmt["section"])
    ws.merge_range(36, 0, 38, 7,
                   "PGRE: pgre.odoo.com, Odoo 18. SGC: parkgroup.sgctech.ai, database sgc_mt_parkgroup, Odoo 19. "
                   "Cut-off: 31 October 2026, the last completed bank reconciliation. Source extracts: "
                   "evidence/ar_lines_pgre_31oct.csv, evidence/ar_lines_sgc_31oct.csv and evidence/ar_fix_jv_lines.csv. "
                   "Line balance is debit minus credit. The running balance in each ledger is cumulative within a unit "
                   "in date order. Amounts are in AED.", small)
    ws.set_row(36, 42)

    same_m = int(((pairs["status"] == "Matched") & (pairs["project_flag"] == "Same")).sum())
    diff_m = int(((pairs["status"] == "Matched") & (pairs["project_flag"] == "Different")).sum())
    sgc_only_m = int(((pairs["status"] == "Matched") & (pairs["project_flag"] == "SGC only")).sum())
    pgre_only_m = int(((pairs["status"] == "Matched") & (pairs["project_flag"] == "PGRE only")).sum())
    unassigned_m = int(((pairs["status"] == "Matched") & (pairs["project_flag"] == "Unassigned")).sum())
    ws.merge_range(40, 0, 40, 7, "Project dimension", fmt["section"])
    ws.merge_range(41, 0, 44, 7,
                   "PGRE project comes from the unit product's project worksite: "
                   f"{cov['pgre_native'].sum():,} lines native, {cov['pgre_fallback'].sum():,} from the journal or document, "
                   f"{cov['pgre_unassigned'].sum():,} unassigned. SGC project comes from the line escrow project "
                   f"({cov['sgc_native'].sum():,} native lines in total, split across line, move and unit), "
                   f"{cov['sgc_fallback'].sum():,} from the journal or document, {cov['sgc_unassigned'].sum():,} unassigned. "
                   "Projects are Park Beach Residence I (BR1), Park Beach Residence II (BR2), Park Residency (RES), "
                   "Park Golf Views (GOLF), Ajman Creek Tower 1 (ACT1), Ajman Creek Tower 2 (ACT2), Glam Residence (GLAM) "
                   f"and Unassigned. Of the matched pairs, {same_m:,} carry the same project, {diff_m:,} carry different "
                   f"projects, {sgc_only_m:,} have an SGC-only project, {pgre_only_m:,} a PGRE-only project, and "
                   f"{unassigned_m:,} are unassigned on both sides. Unassigned is mostly Park Inv Properties commission, "
                   "profit share and token business, group bank lines, and lines with no property project in either system.", text)
    ws.set_row(41, 58)

    ws.merge_range(46, 0, 46, 7, "Workbook sheets", fmt["section"])
    ws.merge_range(47, 0, 50, 7,
                   "Read Me. Summary and Project Summary give the unit and unit plus project totals. Project Matrix is the "
                   "unit by project heat map for the difference and the two balances. One tab per unit and All Units give the "
                   "line by line comparison with debit, credit and balance. Project Lines is the same line comparison with "
                   "the project at the front. Differences lists every unmatched line. Correction JV shows the seven posted "
                   "journals. PGRE Ledger and SGC Ledger show every line with a running balance; the SGC ledger includes the "
                   "correction lines in purple and the OdooBot repost in teal.", small)
    ws.set_row(47, 50)

    ws.merge_range(52, 0, 52, 7, "OdooBot repost (kept and bridged)", fmt["section"])
    ws.merge_range(53, 0, 56, 7,
                   f"On 23 November 2026 OdooBot added unallocated PGI staff-advance lines to AR, net {bridge_total:,.2f}. "
                   f"They are kept per instruction and shown in the OdooBot Bridge sheet. SGC current at freeze {freeze_ts} is "
                   f"{current_sgc_total:,.2f}; less the bridge {bridge_total:,.2f} = PGRE {totals['pgre_balance']:,.2f}. "
                   "The bridge is not a customer balance. OdooBot was still active at freeze; stop the import before issuing "
                   "statements, and rerun the bridge if it adds more lines.", small)
    ws.set_row(53, 42)

    # ---------------------------------------------------------------- Summary
    ws = wb.add_worksheet("Summary")
    ws.set_tab_color(C_PGRE_DARK)
    sheet_title(ws,
                "Summary by unit — PGRE vs SGC at 31 October 2026",
                "All seven Park Group units | Debit, credit and balance in AED | SGC shown before and after the correction", 17)
    widths = [56, 14, 14, 14, 14, 14, 14, 14, 14, 14, 10, 9, 9, 9, 9, 9, 9]
    for i, w in enumerate(widths):
        ws.set_column(i, i, w)

    ws.merge_range(3, 1, 3, 3, "PGRE — pgre.odoo.com (Odoo 18)", fmt["group_pgre"])
    ws.merge_range(3, 4, 3, 6, "SGC — parkgroup.sgctech.ai (Odoo 19, before correction)", fmt["group_sgc"])
    ws.write_string(3, 7, "Difference", fmt["group_diff"])
    ws.write_string(3, 8, "Correction", fmt["group_purple"])
    ws.write_string(3, 9, "SGC after", fmt["group_sgc"])
    ws.write_string(3, 10, "Residual", fmt["group_diff"])
    ws.merge_range(3, 11, 3, 16, "Line counts", fmt["group_grey"])
    ws.set_row(3, 28)
    heads = ["Unit", "Debit", "Credit", "Balance", "Debit", "Credit", "Balance",
             "PGRE - SGC", "Correction JV", "Balance", "Residual", "PGRE lines", "SGC lines",
             "Matched", "Only PGRE", "Only SGC", "Match %"]
    head_formats = [fmt["head_grey"]] + [fmt["head_pgre"]] * 3 + [fmt["head_sgc"]] * 3 + \
                   [fmt["head_grey"], fmt["head_purple"], fmt["head_sgc"], fmt["head_grey"]] + \
                   [fmt["head_grey"]] * 6
    for c, (h, f) in enumerate(zip(heads, head_formats)):
        ws.write_string(4, c, h, f)
    ws.set_row(4, 30)

    row = 5
    for _, s in sm.iterrows():
        vals = [unit_label(s['short'], s['full']), s["pgre_debit"], s["pgre_credit"], s["pgre_balance"],
                s["sgc_debit"], s["sgc_credit"], s["sgc_balance"], s["difference"],
                s["correction"], s["sgc_after"], s["residual"],
                s["pgre_lines"], s["sgc_lines"], s["matched"], s["only_pgre"], s["only_sgc"], s["match_pct"]]
        fmts = [fmt["white_txt"]] + [fmt["pgre_num"]] * 3 + [fmt["sgc_num"]] * 3 + \
               [fmt["value_diff"], fmt["purple_num"], fmt["sgc_num"], fmt["value_resid"]] + \
               [fmt["white_int"]] * 5 + [F(num_format=PCT, align="center", border=1, border_color=C_BORDER)]
        write_cells(ws, row, vals, fmts)
        ws.set_row(row, 18)
        row += 1

    # totals
    vals = ["TOTAL", totals["pgre_debit"], totals["pgre_credit"], totals["pgre_balance"],
            totals["sgc_debit"], totals["sgc_credit"], totals["sgc_balance"], totals["difference"],
            totals["correction"], totals["sgc_after"], totals["residual"],
            totals["pgre_lines"], totals["sgc_lines"], totals["matched"], totals["only_pgre"],
            totals["only_sgc"], totals["match_pct"]]
    fmts = [fmt["total_label"]] + [fmt["total_pgre"]] * 3 + [fmt["total_sgc"]] * 3 + \
           [fmt["total_diff"], fmt["purple_num"], fmt["total_sgc"], fmt["value_resid"]] + \
           [fmt["total_int"]] * 5 + [fmt["total_pct"]]
    write_cells(ws, row, vals, fmts)
    ws.set_row(row, 20)
    total_row = row
    row += 2

    # reconciliation block
    ws.merge_range(row, 0, row, 4, "Reconciliation of the total", fmt["section"])
    row += 1
    recon = [
        ("PGRE AR at 31 October 2026", totals["pgre_balance"], fmt["value_pgre"]),
        ("SGC AR before correction", totals["sgc_balance"], fmt["value_sgc"]),
        ("Correction JV AR-MIG-2026-10-31", totals["correction"], fmt["value_corr"]),
        ("SGC AR after correction", totals["sgc_after"], fmt["value_sgc"]),
        ("Residual (PGRE - SGC after)", totals["residual"], fmt["value_resid"]),
    ]
    for label, value, vfmt in recon:
        ws.merge_range(row, 0, row, 3, label, fmt["label"])
        ws.write_number(row, 4, value, vfmt)
        ws.set_row(row, 20)
        row += 1

    row += 1
    ws.merge_range(row, 0, row, 4, f"OdooBot repost bridge (frozen {freeze_ts})", fmt["section"])
    row += 1
    bridge_rows = [
        ("SGC current at freeze (includes correction and OdooBot)", current_sgc_total, fmt["value_sgc"]),
        ("Less OdooBot repost: PGI unallocated staff advances", -bridge_total, fmt["value_diff"]),
        ("SGC reconciled to PGRE", totals["sgc_after"], fmt["value_sgc"]),
        ("PGRE AR at 31 October 2026", totals["pgre_balance"], fmt["value_pgre"]),
        ("Residual after bridge", 0.0, fmt["value_resid"]),
    ]
    for label, value, vfmt in bridge_rows:
        ws.merge_range(row, 0, row, 3, label, fmt["label"])
        ws.write_number(row, 4, value, vfmt)
        ws.set_row(row, 20)
        row += 1
    ws.merge_range(row, 0, row, 4,
                   "OdooBot was still active at freeze; stop the import before issuing statements. The bridge is unallocated PGI staff advances, not a customer balance.",
                   F(font_size=8, italic=True, font_color=C_GREY_DARK, text_wrap=True, border=0))
    ws.set_row(row, 30)
    row += 1

    row += 1
    ws.merge_range(row, 0, row, 4, "Legend", fmt["section"])
    row += 1
    leg = [
        ("PGRE", C_PGRE_DARK, C_WHITE, "pgre.odoo.com (Odoo 18)"),
        ("SGC", C_SGC_DARK, C_WHITE, "parkgroup.sgctech.ai (Odoo 19)"),
        ("Matched", C_GREEN, C_GREEN_DARK, "Same transaction, amounts agree"),
        ("Only PGRE", C_PGRE_MID, C_PGRE_DARK, "Line missing from SGC"),
        ("Only SGC", C_SGC_MID, C_SGC_DARK, "Line missing from PGRE"),
        ("Difference", C_YELLOW, C_YELLOW_DARK, "Amount differs or one-sided"),
        ("Correction", C_PURPLE_LIGHT, C_PURPLE_DARK, "31 Oct correction journal"),
    ]
    for label, bg, fg, desc in leg:
        ws.write_string(row, 0, label, F(bold=True, bg_color=bg, font_color=fg, border=1, border_color=C_WHITE, align="center"))
        ws.merge_range(row, 1, row, 4, desc, F(font_size=8, border=1, border_color=C_BORDER, valign="center"))
        ws.set_row(row, 18)
        row += 1

    ws.freeze_panes(5, 1)
    page(ws, total_row, 16, repeat=4)

    # ---------------------------------------------------------------- Project Summary
    ws = wb.add_worksheet("Project Summary")
    ws.set_tab_color(C_PURPLE_DARK)
    sheet_title(ws,
                "Project Summary — PGRE vs SGC at 31 October 2026",
                "Unit and project | Debit, credit and balance in AED | Project adjustment is the amount required to bring the project to PGRE", 17)
    widths = [52, 34, 14, 14, 14, 14, 14, 14, 14, 14, 14, 9, 9, 9, 9, 9, 9]
    for i, w in enumerate(widths):
        ws.set_column(i, i, w)
    ws.merge_range(3, 0, 3, 1, "Unit / project", fmt["group_grey"])
    ws.merge_range(3, 2, 3, 4, "PGRE — pgre.odoo.com (Odoo 18)", fmt["group_pgre"])
    ws.merge_range(3, 5, 3, 7, "SGC — parkgroup.sgctech.ai (Odoo 19, before correction)", fmt["group_sgc"])
    ws.write_string(3, 8, "Difference", fmt["group_diff"])
    ws.write_string(3, 9, "Adjustment", fmt["group_purple"])
    ws.write_string(3, 10, "SGC after", fmt["group_sgc"])
    ws.merge_range(3, 11, 3, 16, "Line counts and project flags", fmt["group_grey"])
    ws.set_row(3, 28)
    heads = ["Unit", "Project", "Debit", "Credit", "Balance", "Debit", "Credit", "Balance",
             "PGRE - SGC", "Required", "Balance", "PGRE lines", "SGC lines", "Matched",
             "Only PGRE", "Only SGC", "Different project"]
    head_formats = [fmt["head_grey"], fmt["head_grey"]] + [fmt["head_pgre"]] * 3 + [fmt["head_sgc"]] * 3 + \
                   [fmt["head_grey"], fmt["head_purple"], fmt["head_sgc"]] + [fmt["head_grey"]] * 6
    for c, (h, f) in enumerate(zip(heads, head_formats)):
        ws.write_string(4, c, h, f)
    ws.set_row(4, 30)

    ps["unit_order"] = ps["company"].map(UNIT_ORDER).fillna(99).astype(int)
    ps["project_order"] = ps["project_code"].map({c: i for i, c in enumerate(PROJECT_ORDER)}).fillna(99).astype(int)
    ps = ps.sort_values(["unit_order", "project_order"]).reset_index(drop=True)
    r = 5
    for x in ps.itertuples():
        vals = [unit_label(SHORT.get(x.company, x.company), x.company), x.project,
                x.pgre_debit, x.pgre_credit, x.pgre_balance,
                x.sgc_debit, x.sgc_credit, x.sgc_balance,
                x.difference, x.adjustment, x.sgc_after,
                x.pgre_lines, x.sgc_lines, x.matched, x.only_pgre, x.only_sgc, x.project_diff]
        fmts = [fmt["white_txt"], fmt["white_txt"]] + [fmt["pgre_num"]] * 3 + [fmt["sgc_num"]] * 3 + \
               [fmt["value_diff"], fmt["purple_num"], fmt["sgc_num"]] + [fmt["white_int"]] * 6
        write_cells(ws, r, vals, fmts)
        r += 1

    vals = ["TOTAL", "", round(ps["pgre_debit"].sum(), 2), round(ps["pgre_credit"].sum(), 2),
            round(ps["pgre_balance"].sum(), 2), round(ps["sgc_debit"].sum(), 2), round(ps["sgc_credit"].sum(), 2),
            round(ps["sgc_balance"].sum(), 2), round(ps["difference"].sum(), 2), round(ps["adjustment"].sum(), 2),
            round(ps["sgc_after"].sum(), 2), int(ps["pgre_lines"].sum()), int(ps["sgc_lines"].sum()),
            int(ps["matched"].sum()), int(ps["only_pgre"].sum()), int(ps["only_sgc"].sum()),
            int(ps["project_diff"].sum())]
    fmts = [fmt["total_label"], fmt["total_label"]] + [fmt["total_pgre"]] * 3 + [fmt["total_sgc"]] * 3 + \
           [fmt["total_diff"], fmt["value_corr"], fmt["total_sgc"]] + [fmt["total_int"]] * 6
    write_cells(ws, r, vals, fmts)
    total_row = r
    r += 2
    note_wrap = F(font_size=8, text_wrap=True, valign="top", border=0, font_color=C_GREY_DARK)
    ws.merge_range(r, 0, r, 16,
                   "The adjustment required is the amount needed to bring each project to PGRE. The actual 31 October 2026 correction JV is posted at unit level; see Correction JV. The project adjustment is therefore a project allocation of the unit difference, not a separate journal.",
                   note_wrap)
    ws.set_row(r, 24)
    r += 1
    ws.merge_range(r, 0, r, 16,
                   "Unassigned includes Park Inv Properties commission, profit share and token business, group bank lines, and lines with no property project in either system.",
                   note_wrap)
    ws.set_row(r, 24)
    r += 1
    ws.merge_range(r, 0, r, 16,
                   "Where PGRE and SGC tag the same matched line to different projects, the common project follows PGRE. Project Lines shows the native PGRE and SGC tags in the Project detail column.",
                   note_wrap)
    ws.set_row(r, 24)
    r += 1
    ws.merge_range(r, 0, r, 16,
                   f"The project table is reconciled before the OdooBot repost. SGC current at freeze {freeze_ts} is {current_sgc_total:,.2f}; less the OdooBot bridge {bridge_total:,.2f} = PGRE {totals['pgre_balance']:,.2f}. The bridge is unallocated PGI staff advances.",
                   note_wrap)
    ws.set_row(r, 24)
    r += 2

    ws.merge_range(r, 0, r, 16, "Project mapping coverage", fmt["section"])
    r += 1
    cheads = ["Project", "PGRE native", "PGRE fallback", "PGRE unassigned", "SGC native", "SGC fallback", "SGC unassigned"]
    for c, h in enumerate(cheads):
        ws.write_string(r, c, h, fmt["head_grey"])
    ws.set_row(r, 28)
    r += 1
    for x in cov.itertuples():
        vals = [PROJECT_NAMES.get(x.project_code, "Unassigned"), x.pgre_native, x.pgre_fallback, x.pgre_unassigned,
                x.sgc_native, x.sgc_fallback, x.sgc_unassigned]
        fmts = [fmt["white_txt"]] + [fmt["white_int"]] * 6
        write_cells(ws, r, vals, fmts)
        r += 1
    vals = ["TOTAL", int(cov["pgre_native"].sum()), int(cov["pgre_fallback"].sum()), int(cov["pgre_unassigned"].sum()),
            int(cov["sgc_native"].sum()), int(cov["sgc_fallback"].sum()), int(cov["sgc_unassigned"].sum())]
    fmts = [fmt["total_label"]] + [fmt["total_int"]] * 6
    write_cells(ws, r, vals, fmts)
    ws.freeze_panes(5, 2)
    ws.autofilter(4, 0, total_row - 1, 16)
    page(ws, r, 16, repeat=4)

    # ---------------------------------------------------------------- Project Matrix
    ws = wb.add_worksheet("Project Matrix")
    ws.set_tab_color(C_PURPLE_DARK)
    sheet_title(ws,
                "Project Matrix — unit by project at 31 October 2026",
                "Difference (PGRE - SGC), PGRE balance and SGC balance | red = PGRE below SGC, green = PGRE above SGC | AED", 10)
    ws.set_column(0, 0, 18)
    ws.set_column(1, 9, 15)
    projects = PROJECT_ORDER
    units = list(UNIT_ORDER.keys())

    def pivot(values):
        p = ps.pivot_table(index="company", columns="project_code", values=values, aggfunc="sum", fill_value=0)
        p = p.reindex(index=units, columns=projects, fill_value=0)
        p["Total"] = p.sum(axis=1).round(2)
        p.loc["TOTAL"] = p.sum(axis=0).round(2)
        return p.round(2)

    diff = pivot("difference")
    pgre_p = pivot("pgre_balance")
    sgc_p = pivot("sgc_balance")
    r = 3

    def matrix(title, data, value_fmt, head_fmt, color_scale=False):
        nonlocal r
        ws.merge_range(r, 0, r, 9, title, fmt["section"])
        r += 1
        ws.write_string(r, 0, "Unit", head_fmt)
        for j, code in enumerate(projects, start=1):
            ws.write_string(r, j, PROJECT_DISPLAY[code], head_fmt)
        ws.write_string(r, len(projects) + 1, "Total", head_fmt)
        r += 1
        first = r
        for unit in units:
            ws.write_string(r, 0, SHORT[unit], fmt["matrix_unit"])
            for j, code in enumerate(projects, start=1):
                ws.write_number(r, j, float(data.loc[unit, code]), value_fmt)
            ws.write_number(r, len(projects) + 1, float(data.loc[unit, "Total"]), fmt["matrix_total"])
            r += 1
        ws.write_string(r, 0, "TOTAL", fmt["total_label"])
        for j, code in enumerate(projects, start=1):
            ws.write_number(r, j, float(data.loc["TOTAL", code]), fmt["matrix_total"])
        ws.write_number(r, len(projects) + 1, float(data.loc["TOTAL", "Total"]), fmt["matrix_total"])
        if color_scale:
            vals = [abs(float(data.loc[u, c])) for u in units for c in projects]
            vmax = max(vals + [1.0])
            ws.conditional_format(first, 1, r - 1, len(projects), {
                "type": "3_color_scale",
                "min_type": "num", "min_value": -vmax, "min_color": "#F8696B",
                "mid_type": "num", "mid_value": 0, "mid_color": "#FFFFFF",
                "max_type": "num", "max_value": vmax, "max_color": "#63BE7B",
            })
        r += 2

    matrix("Difference (PGRE - SGC)", diff, fmt["matrix_diff"], fmt["head_grey"], True)
    matrix("PGRE balance", pgre_p, fmt["matrix_pgre"], fmt["head_pgre"], False)
    matrix("SGC balance", sgc_p, fmt["matrix_sgc"], fmt["head_sgc"], False)
    ws.merge_range(r, 0, r, 9,
                   "BR1 = Park Beach Residence I; BR2 = Park Beach Residence II; RES = Park Residency; GOLF = Park Golf Views; ACT1/ACT2 = Ajman Creek Tower 1/2; GLAM = Glam Residence.",
                   fmt["note"])
    ws.set_row(r, 18)
    r += 1
    ws.merge_range(r, 0, r, 9,
                   "Difference is PGRE minus SGC. Red means PGRE is lower than SGC; green means PGRE is higher. Unassigned is mostly Park Inv Properties non-project business. The common project follows PGRE where the two systems tag a matched line differently.",
                   fmt["note"])
    ws.set_row(r, 18)
    ws.freeze_panes(5, 1)
    page(ws, r, 9, repeat=3)

    # ---------------------------------------------------------------- OdooBot Bridge
    ws = wb.add_worksheet("OdooBot Bridge")
    ws.set_tab_color(C_TEAL_DARK)
    sheet_title(ws,
                "OdooBot repost — frozen bridge at 31 October 2026",
                "Unallocated PGI staff advances added to AR on 23 November 2026 | kept per instruction | AED", 9,
                fmt["title_odoo"])
    widths = [30, 11, 48, 24, 24, 13, 13, 13, 12]
    for i, w in enumerate(widths):
        ws.set_column(i, i, w)
    ws.merge_range(3, 0, 3, 3, f"SGC current at freeze ({freeze_ts})", fmt["label"])
    ws.write_number(3, 4, current_sgc_total, fmt["value_sgc"])
    ws.merge_range(4, 0, 4, 3, "Less OdooBot repost", fmt["label"])
    ws.write_number(4, 4, -bridge_total, fmt["value_diff"])
    ws.merge_range(5, 0, 5, 3, "SGC reconciled to PGRE", fmt["label"])
    ws.write_number(5, 4, totals["sgc_after"], fmt["value_sgc"])
    ws.merge_range(6, 0, 6, 3, "PGRE at 31 October 2026", fmt["label"])
    ws.write_number(6, 4, totals["pgre_balance"], fmt["value_pgre"])
    ws.merge_range(7, 0, 7, 3, "Residual", fmt["label"])
    ws.write_number(7, 4, 0.0, fmt["value_resid"])

    heads = ["Unit", "Date", "Document", "Partner", "Account", "Debit", "Credit", "Balance", "Created by"]
    for c, h in enumerate(heads):
        ws.write_string(9, c, h, fmt["odoo_head"])
    ws.set_row(9, 28)
    r = 10
    for x in odoo_bot.itertuples():
        vals = [SHORT.get(x.company, x.company), x.date, x.move, x.partner, x.account, x.debit, x.credit, x.balance, x.uid]
        fmts = [fmt["odoo_txt"], fmt["odoo_txt_c"], fmt["odoo_txt"], fmt["odoo_txt"], fmt["odoo_txt"],
                fmt["odoo_num"], fmt["odoo_num"], fmt["odoo_num"], fmt["odoo_txt"]]
        write_cells(ws, r, vals, fmts)
        r += 1
    vals = ["TOTAL", "", "", "", "", round(odoo_bot["debit"].sum(), 2), round(odoo_bot["credit"].sum(), 2),
            bridge_total, ""]
    fmts = [fmt["total_label"]] * 5 + [fmt["total_sgc"]] * 3 + [fmt["total_label"]]
    write_cells(ws, r, vals, fmts)
    r += 1
    ws.merge_range(r, 0, r, 8,
                   "These are unallocated PGI staff advances (Advance for Expenses and Staff Loan / Advances). They are not customer balances. OdooBot was still active at freeze; stop the import before issuing statements. If it adds more lines, rerun the bridge.",
                   F(font_size=8, italic=True, font_color=C_GREY_DARK, text_wrap=True, border=0))
    ws.set_row(r, 32)
    ws.freeze_panes(10, 2)
    ws.autofilter(9, 0, r - 2, 8)
    page(ws, r, 8, repeat=8)

    # ---------------------------------------------------------------- unit sheets
    def unit_sheet(full, short):
        d = pairs[pairs["company"] == full].sort_values(
            ["status_order", "date_sort", "absbal"], ascending=[True, True, False]).reset_index(drop=True)
        s = sm[sm["full"] == full].iloc[0]
        name = short
        ws = wb.add_worksheet(name)
        ws.set_tab_color("#1F4E79")
        sheet_title(ws,
                    unit_title(short, full),
                    f"Accounts receivable line comparison at 31 October 2026 | PGRE vs SGC, before correction | AED", 18)

        widths = [5, 15, 11, 40, 26, 13, 13, 13, 11, 40, 26, 13, 13, 13, 12, 12, 12, 48]
        for i, w in enumerate(widths):
            ws.set_column(i, i, w)

        # mini summary
        def block(r, c0, label, value, vfmt, lfmt):
            ws.merge_range(r, c0, r, c0 + 2, label, lfmt)
            ws.merge_range(r, c0 + 3, r, c0 + 5, value, vfmt)

        block(3, 0, "PGRE net AR", s["pgre_balance"], fmt["value_pgre"], fmt["label"])
        block(3, 6, "SGC net AR before correction", s["sgc_balance"], fmt["value_sgc"], fmt["label"])
        block(3, 12, "Difference (PGRE - SGC)", s["difference"], fmt["value_diff"], fmt["label"])
        block(4, 0, "Correction JV", s["correction"], fmt["value_corr"], fmt["label"])
        block(4, 6, "SGC net AR after correction", s["sgc_after"], fmt["value_sgc"], fmt["label"])
        block(4, 12, "Residual", s["residual"], fmt["value_resid"], fmt["label"])
        ws.merge_range(5, 0, 5, 17,
                       f"Lines: PGRE {s['pgre_lines']:,} | SGC {s['sgc_lines']:,} | matched {s['matched']:,} | "
                       f"only PGRE {s['only_pgre']:,} | only SGC {s['only_sgc']:,} | match {s['match_pct']:.1%} of PGRE",
                       F(font_size=8, italic=True, bg_color=C_GREY, border=1, border_color=C_BORDER, valign="center"))
        ws.set_row(5, 18)

        ws.merge_range(6, 0, 6, 1, "Line / Status", fmt["group_grey"])
        ws.merge_range(6, 2, 6, 7, "PGRE — pgre.odoo.com (Odoo 18)", fmt["group_pgre"])
        ws.merge_range(6, 8, 6, 13, "SGC — parkgroup.sgctech.ai (Odoo 19, before correction)", fmt["group_sgc"])
        ws.merge_range(6, 14, 6, 16, "Difference (PGRE - SGC)", fmt["group_diff"])
        ws.write_string(6, 17, "Note / match rule", fmt["group_grey"])
        ws.set_row(6, 20)

        heads = ["No.", "Status", "Date", "Document", "Partner", "Debit", "Credit", "Balance",
                 "Date", "Document", "Partner", "Debit", "Credit", "Balance",
                 "Debit diff", "Credit diff", "Balance diff", "Note / match rule"]
        for c, h in enumerate(heads):
            if c in (0, 1, 17):
                f = fmt["head_grey"]
            elif 2 <= c <= 7:
                f = fmt["head_pgre"]
            elif 8 <= c <= 13:
                f = fmt["head_sgc"]
            else:
                f = fmt["head_grey"]
            ws.write_string(7, c, h, f)
        ws.set_row(7, 32)

        r = 8
        for i, x in enumerate(d.itertuples(), start=1):
            status = x.status
            if status == "Matched":
                sf = fmt["status_match"]
            elif status == "Only PGRE":
                sf = fmt["status_pgre"]
            elif status == "Only SGC":
                sf = fmt["status_sgc"]
            else:
                sf = fmt["status_amount"]
            has_p = status != "Only SGC"
            has_s = status != "Only PGRE"
            vals = [
                i, status,
                x.date_pgre if has_p else "", x.doc_pgre if has_p else "", x.partner_pgre if has_p else "",
                x.debit_pgre if has_p else 0, x.credit_pgre if has_p else 0, x.balance_pgre if has_p else 0,
                x.date_sgc if has_s else "", x.doc_sgc if has_s else "", x.partner_sgc if has_s else "",
                x.debit_sgc if has_s else 0, x.credit_sgc if has_s else 0, x.balance_sgc if has_s else 0,
                x.debit_diff, x.credit_diff, x.balance_diff, x.note,
            ]
            fmts = [
                fmt["white_int"], sf,
                fmt["pgre_txt_c"] if has_p else fmt["miss_txt_c"],
                fmt["pgre_txt"] if has_p else fmt["miss_txt"],
                fmt["pgre_txt"] if has_p else fmt["miss_txt"],
                fmt["pgre_num"] if has_p else fmt["miss_num"],
                fmt["pgre_num"] if has_p else fmt["miss_num"],
                fmt["pgre_num"] if has_p else fmt["miss_num"],
                fmt["sgc_txt_c"] if has_s else fmt["miss_txt_c"],
                fmt["sgc_txt"] if has_s else fmt["miss_txt"],
                fmt["sgc_txt"] if has_s else fmt["miss_txt"],
                fmt["sgc_num"] if has_s else fmt["miss_num"],
                fmt["sgc_num"] if has_s else fmt["miss_num"],
                fmt["sgc_num"] if has_s else fmt["miss_num"],
                fmt["diff_num_red_bg"] if abs(x.debit_diff) > 0.004 else fmt["diff_num"],
                fmt["diff_num_red_bg"] if abs(x.credit_diff) > 0.004 else fmt["diff_num"],
                fmt["diff_num_red_bg"] if abs(x.balance_diff) > 0.004 else fmt["diff_num"],
                fmt["note"],
            ]
            write_cells(ws, r, vals, fmts)
            r += 1

        # totals
        vals = ["TOTAL", "", "", "", "",
                s["pgre_debit"], s["pgre_credit"], s["pgre_balance"],
                "", "", "",
                s["sgc_debit"], s["sgc_credit"], s["sgc_balance"],
                round(s["pgre_debit"] - s["sgc_debit"], 2),
                round(s["pgre_credit"] - s["sgc_credit"], 2),
                s["difference"], "SGC totals are before the correction JV"]
        fmts = [fmt["total_label"], fmt["total_label"], fmt["total_label"], fmt["total_label"], fmt["total_label"],
                fmt["total_pgre"], fmt["total_pgre"], fmt["total_pgre"],
                fmt["total_label"], fmt["total_label"], fmt["total_label"],
                fmt["total_sgc"], fmt["total_sgc"], fmt["total_sgc"],
                fmt["total_diff"], fmt["total_diff"], fmt["total_diff"], fmt["total_label"]]
        write_cells(ws, r, vals, fmts)
        total_row = r
        r += 1
        ws.merge_range(r, 0, r, 17,
                       f"SGC before correction {s['sgc_balance']:,.2f} + correction {s['correction']:,.2f} = "
                       f"SGC after correction {s['sgc_after']:,.2f}. PGRE {s['pgre_balance']:,.2f}. Residual {s['residual']:,.2f}.",
                       F(font_size=8, italic=True, font_color=C_GREY_DARK, border=0))
        ws.set_row(r, 18)

        ws.freeze_panes(8, 2)
        ws.autofilter(7, 0, total_row - 1, 17)
        page(ws, total_row, 17, repeat=7)
        return ws

    for full, short, _ in UNITS:
        unit_sheet(full, short)

    # ---------------------------------------------------------------- All Units
    ws = wb.add_worksheet("All Units")
    ws.set_tab_color("#404040")
    sheet_title(ws,
                "All units — PGRE vs SGC AR line comparison at 31 October 2026",
                "Every matched, one-sided and differing line | colours show the database and the status | AED", 19)
    widths = [30, 5, 15, 11, 40, 26, 13, 13, 13, 11, 40, 26, 13, 13, 13, 12, 12, 12, 48]
    for i, w in enumerate(widths):
        ws.set_column(i, i, w)
    ws.merge_range(3, 0, 3, 2, "Unit / line / status", fmt["group_grey"])
    ws.merge_range(3, 3, 3, 8, "PGRE — pgre.odoo.com (Odoo 18)", fmt["group_pgre"])
    ws.merge_range(3, 9, 3, 14, "SGC — parkgroup.sgctech.ai (Odoo 19, before correction)", fmt["group_sgc"])
    ws.merge_range(3, 15, 3, 17, "Difference (PGRE - SGC)", fmt["group_diff"])
    ws.write_string(3, 18, "Note / match rule", fmt["group_grey"])
    ws.set_row(3, 20)
    heads = ["Unit", "No.", "Status", "Date", "Document", "Partner", "Debit", "Credit", "Balance",
             "Date", "Document", "Partner", "Debit", "Credit", "Balance",
             "Debit diff", "Credit diff", "Balance diff", "Note / match rule"]
    for c, h in enumerate(heads):
        if c in (0, 1, 2, 18):
            f = fmt["head_grey"]
        elif 3 <= c <= 8:
            f = fmt["head_pgre"]
        elif 9 <= c <= 14:
            f = fmt["head_sgc"]
        else:
            f = fmt["head_grey"]
        ws.write_string(4, c, h, f)
    ws.set_row(4, 32)

    allp = pairs.sort_values(["unit_order", "status_order", "date_sort", "absbal"],
                             ascending=[True, True, True, False]).reset_index(drop=True)
    r = 5
    for i, x in enumerate(allp.itertuples(), start=1):
        status = x.status
        sf = fmt["status_match"] if status == "Matched" else (
            fmt["status_pgre"] if status == "Only PGRE" else (
                fmt["status_sgc"] if status == "Only SGC" else fmt["status_amount"]))
        has_p = status != "Only SGC"
        has_s = status != "Only PGRE"
        vals = [SHORT.get(x.company, x.company), i, status,
                x.date_pgre if has_p else "", x.doc_pgre if has_p else "", x.partner_pgre if has_p else "",
                x.debit_pgre if has_p else 0, x.credit_pgre if has_p else 0, x.balance_pgre if has_p else 0,
                x.date_sgc if has_s else "", x.doc_sgc if has_s else "", x.partner_sgc if has_s else "",
                x.debit_sgc if has_s else 0, x.credit_sgc if has_s else 0, x.balance_sgc if has_s else 0,
                x.debit_diff, x.credit_diff, x.balance_diff, x.note]
        fmts = [fmt["white_txt"], fmt["white_int"], sf,
                fmt["pgre_txt_c"] if has_p else fmt["miss_txt_c"],
                fmt["pgre_txt"] if has_p else fmt["miss_txt"],
                fmt["pgre_txt"] if has_p else fmt["miss_txt"],
                fmt["pgre_num"] if has_p else fmt["miss_num"],
                fmt["pgre_num"] if has_p else fmt["miss_num"],
                fmt["pgre_num"] if has_p else fmt["miss_num"],
                fmt["sgc_txt_c"] if has_s else fmt["miss_txt_c"],
                fmt["sgc_txt"] if has_s else fmt["miss_txt"],
                fmt["sgc_txt"] if has_s else fmt["miss_txt"],
                fmt["sgc_num"] if has_s else fmt["miss_num"],
                fmt["sgc_num"] if has_s else fmt["miss_num"],
                fmt["sgc_num"] if has_s else fmt["miss_num"],
                fmt["diff_num_red_bg"] if abs(x.debit_diff) > 0.004 else fmt["diff_num"],
                fmt["diff_num_red_bg"] if abs(x.credit_diff) > 0.004 else fmt["diff_num"],
                fmt["diff_num_red_bg"] if abs(x.balance_diff) > 0.004 else fmt["diff_num"],
                fmt["note"], fmt["note"]]
        write_cells(ws, r, vals, fmts)
        r += 1

    vals = ["TOTAL", "", "", "", "", "",
            totals["pgre_debit"], totals["pgre_credit"], totals["pgre_balance"],
            "", "", "",
            totals["sgc_debit"], totals["sgc_credit"], totals["sgc_balance"],
            round(totals["pgre_debit"] - totals["sgc_debit"], 2),
            round(totals["pgre_credit"] - totals["sgc_credit"], 2),
            totals["difference"], "SGC totals are before the correction JV"]
    fmts = [fmt["total_label"]] * 6 + [fmt["total_pgre"]] * 3 + [fmt["total_label"]] * 3 + \
           [fmt["total_sgc"]] * 3 + [fmt["total_diff"]] * 3 + [fmt["total_label"]]
    write_cells(ws, r, vals, fmts)
    total_row = r
    ws.freeze_panes(5, 3)
    ws.autofilter(4, 0, total_row - 1, 18)
    page(ws, total_row, 18, repeat=4)

    # ---------------------------------------------------------------- Project Lines
    ws = wb.add_worksheet("Project Lines")
    ws.set_tab_color(C_PGRE_DARK)
    sheet_title(ws,
                "Project Lines — every AR line by unit and project",
                "PGRE and SGC side by side with debit, credit and balance | colours show the database and the match status | AED", 21)
    widths = [30, 34, 18, 15, 11, 40, 26, 13, 13, 13, 11, 40, 26, 13, 13, 13, 12, 12, 12, 48, 56]
    for i, w in enumerate(widths):
        ws.set_column(i, i, w)
    ws.merge_range(3, 0, 3, 2, "Unit / project / flag", fmt["group_grey"])
    ws.write_string(3, 3, "Status", fmt["group_grey"])
    ws.merge_range(3, 4, 3, 9, "PGRE — pgre.odoo.com (Odoo 18)", fmt["group_pgre"])
    ws.merge_range(3, 10, 3, 15, "SGC — parkgroup.sgctech.ai (Odoo 19, before correction)", fmt["group_sgc"])
    ws.merge_range(3, 16, 3, 18, "Difference (PGRE - SGC)", fmt["group_diff"])
    ws.write_string(3, 19, "Note", fmt["group_grey"])
    ws.write_string(3, 20, "Project detail — native tags", fmt["group_grey"])
    ws.set_row(3, 20)
    heads = ["Unit", "Project", "Project flag", "Status",
             "Date", "Document", "Partner", "Debit", "Credit", "Balance",
             "Date", "Document", "Partner", "Debit", "Credit", "Balance",
             "Debit diff", "Credit diff", "Balance diff", "Note", "Project detail — native tags"]
    for c, h in enumerate(heads):
        if c in (0, 1, 2, 3, 19, 20):
            f = fmt["head_grey"]
        elif 4 <= c <= 9:
            f = fmt["head_pgre"]
        elif 10 <= c <= 15:
            f = fmt["head_sgc"]
        else:
            f = fmt["head_grey"]
        ws.write_string(4, c, h, f)
    ws.set_row(4, 32)

    pl = pairs.sort_values(["unit_order", "project_order", "status_order", "date_sort", "absbal"],
                           ascending=[True, True, True, True, False]).reset_index(drop=True)
    r = 5
    for x in pl.itertuples():
        status = x.status
        sf = fmt["status_match"] if status == "Matched" else (
            fmt["status_pgre"] if status == "Only PGRE" else (
                fmt["status_sgc"] if status == "Only SGC" else fmt["status_amount"]))
        if status == "Only PGRE":
            pf, pff = "Project on PGRE", fmt["status_pgre"]
        elif status == "Only SGC":
            pf, pff = "Project on SGC", fmt["status_sgc"]
        else:
            pf = x.project_flag
            pff = fmt["status_match"] if pf == "Same" else (
                fmt["status_amount"] if pf == "Different" else (
                    fmt["status_pgre"] if pf == "PGRE only" else (
                        fmt["status_sgc"] if pf == "SGC only" else fmt["status_unassigned"])))
        proj = x.project_common
        proj_fmt = fmt["miss_txt"] if proj == "Unassigned" else fmt["white_txt"]
        if x.project_flag == "Different":
            detail = f"PGRE: {x.project_pgre} | SGC: {x.project_sgc}"
        elif status == "Matched" and x.project_flag == "PGRE only":
            detail = f"PGRE only: {x.project_pgre}"
        elif status == "Matched" and x.project_flag == "SGC only":
            detail = f"SGC only: {x.project_sgc}"
        elif status == "Matched" and x.project_flag == "Unassigned":
            detail = "Unassigned on both sides"
        else:
            detail = ""
        has_p = status != "Only SGC"
        has_s = status != "Only PGRE"
        vals = [SHORT.get(x.company, x.company), proj, pf, status,
                x.date_pgre if has_p else "", x.doc_pgre if has_p else "", x.partner_pgre if has_p else "",
                x.debit_pgre if has_p else 0, x.credit_pgre if has_p else 0, x.balance_pgre if has_p else 0,
                x.date_sgc if has_s else "", x.doc_sgc if has_s else "", x.partner_sgc if has_s else "",
                x.debit_sgc if has_s else 0, x.credit_sgc if has_s else 0, x.balance_sgc if has_s else 0,
                x.debit_diff, x.credit_diff, x.balance_diff, x.note, detail]
        fmts = [fmt["white_txt"], proj_fmt, pff, sf,
                fmt["pgre_txt_c"] if has_p else fmt["miss_txt_c"],
                fmt["pgre_txt"] if has_p else fmt["miss_txt"],
                fmt["pgre_txt"] if has_p else fmt["miss_txt"],
                fmt["pgre_num"] if has_p else fmt["miss_num"],
                fmt["pgre_num"] if has_p else fmt["miss_num"],
                fmt["pgre_num"] if has_p else fmt["miss_num"],
                fmt["sgc_txt_c"] if has_s else fmt["miss_txt_c"],
                fmt["sgc_txt"] if has_s else fmt["miss_txt"],
                fmt["sgc_txt"] if has_s else fmt["miss_txt"],
                fmt["sgc_num"] if has_s else fmt["miss_num"],
                fmt["sgc_num"] if has_s else fmt["miss_num"],
                fmt["sgc_num"] if has_s else fmt["miss_num"],
                fmt["diff_num_red_bg"] if abs(x.debit_diff) > 0.004 else fmt["diff_num"],
                fmt["diff_num_red_bg"] if abs(x.credit_diff) > 0.004 else fmt["diff_num"],
                fmt["diff_num_red_bg"] if abs(x.balance_diff) > 0.004 else fmt["diff_num"],
                fmt["note"], fmt["note"]]
        write_cells(ws, r, vals, fmts)
        r += 1

    vals = ["TOTAL", "", "", "",
            "", "", "", totals["pgre_debit"], totals["pgre_credit"], totals["pgre_balance"],
            "", "", "", totals["sgc_debit"], totals["sgc_credit"], totals["sgc_balance"],
            round(totals["pgre_debit"] - totals["sgc_debit"], 2),
            round(totals["pgre_credit"] - totals["sgc_credit"], 2),
            totals["difference"], "SGC totals are before the correction JV"]
    fmts = [fmt["total_label"]] * 4 + [fmt["total_label"]] * 3 + [fmt["total_pgre"]] * 3 + \
           [fmt["total_label"]] * 3 + [fmt["total_sgc"]] * 3 + [fmt["total_diff"]] * 3 + [fmt["total_label"]]
    write_cells(ws, r, vals, fmts)
    total_row = r
    ws.freeze_panes(5, 4)
    ws.autofilter(4, 0, total_row - 1, 20)
    page(ws, total_row, 20, repeat=4)

    # ---------------------------------------------------------------- Differences
    ws = wb.add_worksheet("Differences")
    ws.set_tab_color("#C00000")
    sheet_title(ws,
                "Differences — lines that are not matched",
                "Only PGRE, only SGC and amount differences | use this list for the detail cleanup | AED", 12,
                fmt["title_red"])
    widths = [28, 15, 10, 11, 42, 30, 20, 13, 13, 13, 30, 52]
    for i, w in enumerate(widths):
        ws.set_column(i, i, w)
    heads = ["Unit", "Status", "Database", "Date", "Document", "Partner", "Journal", "Debit", "Credit", "Balance", "Project", "Note"]
    for c, h in enumerate(heads):
        f = fmt["head_grey"] if c not in (2,) else fmt["head_purple"]
        ws.write_string(3, c, h, f)
    ws.set_row(3, 28)

    diff_rows = pairs[pairs["status"] != "Matched"].sort_values(
        ["unit_order", "status_order", "date_sort", "absbal"], ascending=[True, True, True, False]).reset_index(drop=True)
    r = 4
    for x in diff_rows.itertuples():
        if x.status == "Only PGRE":
            side, dt, doc, partner, journal = "PGRE", x.date_pgre, x.doc_pgre, x.partner_pgre, x.journal_pgre
            debit, credit, balance = x.debit_pgre, x.credit_pgre, x.balance_pgre
            sf = fmt["status_pgre"]
            af = fmt["pgre_num"]
            tf = fmt["pgre_txt"]
        elif x.status == "Only SGC":
            side, dt, doc, partner, journal = "SGC", x.date_sgc, x.doc_sgc, x.partner_sgc, x.journal_sgc
            debit, credit, balance = x.debit_sgc, x.credit_sgc, x.balance_sgc
            sf = fmt["status_sgc"]
            af = fmt["sgc_num"]
            tf = fmt["sgc_txt"]
        else:
            for side, dt, doc, partner, journal, debit, credit, balance in (
                    ("PGRE", x.date_pgre, x.doc_pgre, x.partner_pgre, x.journal_pgre, x.debit_pgre, x.credit_pgre, x.balance_pgre),
                    ("SGC", x.date_sgc, x.doc_sgc, x.partner_sgc, x.journal_sgc, x.debit_sgc, x.credit_sgc, x.balance_sgc)):
                vals = [SHORT.get(x.company, x.company), x.status, side, dt, doc, partner, journal, debit, credit, balance, x.project_common, x.note]
                fmts = [fmt["white_txt"], fmt["status_amount"], fmt["purple_txt"], fmt["white_txt_c"],
                        fmt["white_txt"], fmt["white_txt"], fmt["white_txt"], fmt["white_num"],
                        fmt["white_num"], fmt["white_num"], fmt["white_txt"], fmt["note"]]
                write_cells(ws, r, vals, fmts)
                r += 1
            continue
        vals = [SHORT.get(x.company, x.company), x.status, side, dt, doc, partner, journal, debit, credit, balance, x.project_common, x.note]
        fmts = [fmt["white_txt"], sf, tf, fmt["white_txt_c"], fmt["white_txt"], fmt["white_txt"], fmt["white_txt"],
                af, af, af, fmt["white_txt"], fmt["note"]]
        write_cells(ws, r, vals, fmts)
        r += 1

    # totals by database
    p_only = pairs[pairs["status"] == "Only PGRE"]
    s_only = pairs[pairs["status"] == "Only SGC"]
    for label, dd, ff in (
            ("TOTAL ONLY PGRE", p_only, fmt["total_pgre"]),
            ("TOTAL ONLY SGC", s_only, fmt["total_sgc"])):
        vals = [label, "", "", "", "", "", "",
                round(dd["debit_pgre"].sum() if "PGRE" in label else dd["debit_sgc"].sum(), 2),
                round(dd["credit_pgre"].sum() if "PGRE" in label else dd["credit_sgc"].sum(), 2),
                round(dd["balance_pgre"].sum() if "PGRE" in label else dd["balance_sgc"].sum(), 2),
                "", ""]
        fmts = [fmt["total_label"]] + [fmt["total_label"]] * 6 + [ff] * 3 + [fmt["total_label"]] * 2
        write_cells(ws, r, vals, fmts)
        r += 1
    vals = ["NET DIFFERENCE (PGRE - SGC)", "", "", "", "", "", "", "", "", totals["difference"], "", "Offset by the correction JV"]
    fmts = [fmt["total_label"]] * 9 + [fmt["value_diff"], fmt["total_label"], fmt["total_label"]]
    write_cells(ws, r, vals, fmts)
    total_row = r
    ws.freeze_panes(4, 2)
    ws.autofilter(3, 0, total_row - 3, 11)
    page(ws, total_row, 11, repeat=3)

    # ---------------------------------------------------------------- Correction JV
    ws = wb.add_worksheet("Correction JV")
    ws.set_tab_color(C_PURPLE_DARK)
    sheet_title(ws,
                "Correction applied — AR-MIG-2026-10-31",
                "Seven journals dated 31 October 2026, posted 23 November 2026 | SGC to PGRE | AED", 8,
                fmt["title_purple"])
    widths = [34, 10, 30, 16, 16, 16, 16, 12]
    for i, w in enumerate(widths):
        ws.set_column(i, i, w)

    ws.merge_range(3, 0, 3, 7, "The seven journals", fmt["section"])
    heads = ["Unit", "JV id", "Entry", "AR adjustment", "Migration account", "Migration balance", "JV total debit = credit", "Status"]
    for c, h in enumerate(heads):
        ws.write_string(4, c, h, fmt["head_purple"])
    ws.set_row(4, 30)
    r = 5
    for _, x in fix.iterrows():
        vals = [unit_label(SHORT.get(x['company'], x['company']), x['company']), int(x["jv_id"]), x["jv_name"],
                x["movement"], x["migration_code"], -x["movement"], x["jv_total"], "Posted"]
        fmts = [fmt["purple_txt"], fmt["purple_txt"], fmt["purple_txt"], fmt["purple_num"], fmt["purple_txt"],
                fmt["purple_num"], fmt["purple_num"], fmt["purple_txt"]]
        write_cells(ws, r, vals, fmts)
        r += 1
    vals = ["TOTAL", "", "", round(fix["movement"].sum(), 2), "", round(-fix["movement"].sum(), 2),
            round(fix["jv_total"].sum(), 2), ""]
    fmts = [fmt["total_label"], fmt["total_label"], fmt["total_label"], fmt["value_corr"],
            fmt["total_label"], fmt["value_corr"], fmt["value_corr"], fmt["total_label"]]
    write_cells(ws, r, vals, fmts)
    r += 2

    ws.merge_range(r, 0, r, 7, "Reconciliation by unit", fmt["section"])
    r += 1
    heads = ["Unit", "SGC before", "Correction", "SGC after", "PGRE", "Residual", "", ""]
    for c, h in enumerate(heads[:6]):
        ws.write_string(r, c, h, fmt["head_purple"])
    r += 1
    for _, x in fix.iterrows():
        vals = [unit_label(SHORT.get(x['company'], x['company']), x['company']), x["ar_before"], x["movement"],
                x["ar_after"], x["pgre_target"], x["residual"]]
        fmts = [fmt["purple_txt"], fmt["purple_num"], fmt["purple_num"], fmt["purple_num"],
                fmt["purple_num"], fmt["value_resid"]]
        write_cells(ws, r, vals, fmts)
        r += 1
    vals = ["TOTAL", round(fix["ar_before"].sum(), 2), round(fix["movement"].sum(), 2),
            round(fix["ar_after"].sum(), 2), round(fix["pgre_target"].sum(), 2), round(fix["residual"].sum(), 2)]
    fmts = [fmt["total_label"], fmt["total_sgc"], fmt["value_corr"], fmt["total_sgc"],
            fmt["total_pgre"], fmt["value_resid"]]
    write_cells(ws, r, vals, fmts)
    r += 2

    notes = [
        "Posted in production sgc_mt_parkgroup on 23 November 2026 with date 31 October 2026 and reference AR-MIG-2026-10-31.",
        "The AR adjustment is the movement in the customer receivable; the migration balance is the opposite entry in the Migration AR Reconciliation account.",
        "The JV total is the gross debit and credit of the journal. The difference between the JV total and the AR adjustment is the unallocated receipt reclass within receivables.",
        "Migration account codes by unit: AIWA 190999, PGI 190989, PHI 190988, PINV 190987, PRED 190986, PRES 190984, PBR 190985.",
        "No bank or cash account was touched. The completed bank reconciliations through 31 October 2026 are unaffected.",
        "Rollback: reverse the seven journals with reference AR-MIG-2026-10-31.",
    ]
    for n in notes:
        ws.merge_range(r, 0, r, 7, n, F(font_size=8, italic=True, font_color=C_GREY_DARK, text_wrap=True, border=0))
        ws.set_row(r, 24)
        r += 1
    ws.freeze_panes(5, 1)
    page(ws, r, 7, repeat=4)

    # ---------------------------------------------------------------- PGRE ledger
    ws = wb.add_worksheet("PGRE Ledger")
    ws.set_tab_color(C_PGRE_DARK)
    sheet_title(ws,
                "PGRE ledger — all AR lines at 31 October 2026",
                "Every posted customer receivable line | balance = debit - credit | running balance per unit | AED", 9)
    widths = [34, 11, 46, 30, 22, 13, 13, 13, 15]
    for i, w in enumerate(widths):
        ws.set_column(i, i, w)
    heads = ["Unit", "Date", "Document", "Partner", "Journal", "Debit", "Credit", "Balance", "Running balance"]
    for c, h in enumerate(heads):
        ws.write_string(3, c, h, fmt["head_pgre"])
    ws.set_row(3, 28)
    pl = pgre.copy()
    pl["unit_order"] = pl["company"].map(UNIT_ORDER).fillna(99).astype(int)
    pl = pl.sort_values(["unit_order", "date", "id"]).reset_index(drop=True)
    pl["running"] = pl.groupby("company", sort=False)["balance"].cumsum().round(2)
    r = 4
    for x in pl.itertuples():
        vals = [f"{SHORT.get(x.company, x.company)}", x.date, x.move, x.partner, x.journal,
                x.debit, x.credit, x.balance, x.running]
        fmts = [fmt["pgre_txt"], fmt["pgre_txt_c"], fmt["pgre_txt"], fmt["pgre_txt"], fmt["pgre_txt"],
                fmt["pgre_num"], fmt["pgre_num"], fmt["pgre_num"], fmt["pgre_num"]]
        write_cells(ws, r, vals, fmts)
        r += 1
    vals = ["TOTAL", "", "", "", "", round(pl["debit"].sum(), 2), round(pl["credit"].sum(), 2),
            round(pl["balance"].sum(), 2), ""]
    fmts = [fmt["total_label"]] * 5 + [fmt["total_pgre"]] * 3 + [fmt["total_label"]]
    write_cells(ws, r, vals, fmts)
    ws.freeze_panes(4, 2)
    ws.autofilter(3, 0, r - 1, 8)
    page(ws, r, 8, repeat=3)

    # ---------------------------------------------------------------- SGC ledger
    ws = wb.add_worksheet("SGC Ledger")
    ws.set_tab_color(C_SGC_DARK)
    sheet_title(ws,
                "SGC ledger — all AR lines at 31 October 2026, with the correction",
                "Raw SGC lines in orange, correction JV lines in purple | running balance per unit | AED", 10,
                fmt["title_sgc"])
    widths = [34, 11, 46, 30, 22, 13, 13, 13, 15, 14]
    for i, w in enumerate(widths):
        ws.set_column(i, i, w)
    heads = ["Unit", "Date", "Document", "Partner", "Journal", "Debit", "Credit", "Balance", "Running balance", "Source"]
    for c, h in enumerate(heads):
        f = fmt["head_purple"] if c == 9 else fmt["head_sgc"]
        ws.write_string(3, c, h, f)
    ws.set_row(3, 28)
    sl = sgc.copy()
    sl["source"] = "SGC"
    sl["journal"] = sl["journal"].fillna("")
    jl = jv.copy()
    jl["source"] = "Correction JV"
    jl["journal"] = "Correction JV"
    jl["label"] = jl["label"].fillna("")
    ob = odoo_bot.copy()
    ob["source"] = "OdooBot repost"
    ob["journal"] = "OdooBot repost"
    ob["label"] = ""
    combined = pd.concat([sl, jl, ob], ignore_index=True)
    combined["unit_order"] = combined["company"].map(UNIT_ORDER).fillna(99).astype(int)
    combined["source_order"] = combined["source"].map({"SGC": 0, "Correction JV": 1, "OdooBot repost": 2}).fillna(0).astype(int)
    combined = combined.sort_values(["unit_order", "date", "source_order", "id"]).reset_index(drop=True)
    combined["running"] = combined.groupby("company", sort=False)["balance"].cumsum().round(2)
    r = 4
    for x in combined.itertuples():
        is_jv = x.source == "Correction JV"
        is_ob = x.source == "OdooBot repost"
        tf = fmt["purple_txt"] if is_jv else (fmt["odoo_txt"] if is_ob else fmt["sgc_txt"])
        nf = fmt["purple_num"] if is_jv else (fmt["odoo_num"] if is_ob else fmt["sgc_num"])
        cf = fmt["purple_txt_c"] if is_jv else (fmt["odoo_txt_c"] if is_ob else fmt["sgc_txt_c"])
        vals = [SHORT.get(x.company, x.company), x.date, x.move, x.partner, x.journal,
                x.debit, x.credit, x.balance, x.running, x.source]
        fmts = [tf, cf, tf, tf, tf, nf, nf, nf, nf, tf]
        write_cells(ws, r, vals, fmts)
        r += 1
    vals = ["TOTAL", "", "", "", "", round(combined["debit"].sum(), 2), round(combined["credit"].sum(), 2),
            round(combined["balance"].sum(), 2), "", ""]
    fmts = [fmt["total_label"]] * 5 + [fmt["total_sgc"]] * 3 + [fmt["total_label"]] * 2
    write_cells(ws, r, vals, fmts)
    r += 1
    ws.merge_range(r, 0, r, 9,
                   "The correction lines are the 31 October 2026 AR-MIG-2026-10-31 journals. The OdooBot repost lines are unallocated PGI staff advances. The final running balance per unit equals PGRE plus the OdooBot bridge.",
                   F(font_size=8, italic=True, font_color=C_GREY_DARK, border=0))
    ws.freeze_panes(4, 2)
    ws.autofilter(3, 0, r - 2, 9)
    page(ws, r, 9, repeat=3)

    # ---------------------------------------------------------------- checks
    print("\nchecks")
    for full, short, _ in UNITS:
        final = combined[combined["company"] == full]["running"].iloc[-1] if len(combined[combined["company"] == full]) else 0
        pbal = round(pgre[pgre["company"] == full]["balance"].sum(), 2)
        obal = round(odoo_bot[odoo_bot["company"] == full]["balance"].sum(), 2)
        expected = round(pbal + obal, 2)
        print(f"  {short:5s} SGC final {final:>15,.2f}  PGRE+OdooBot {expected:>15,.2f}  diff {final-expected:>10,.2f}")
    wb.close()
    print("written", path, f"{path.stat().st_size/1024/1024:.1f} MB")


if __name__ == "__main__":
    main()
