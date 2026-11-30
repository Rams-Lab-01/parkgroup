"""Compare the Park Residency PDF inventory against Odoo 19 (sgc_mt_parkgroup).

Inputs
  evidence/odoo_units_raw.psv   psql dump of property_details for project 139
  evidence/odoo_contracts.psv   psql dump of sale_contract for those units
  PDF: "PR Inventory - Original Do NOT Use (3).pdf"

Outputs (deliverables/)
  01_raw_pdf_inventory.csv
  02_odoo_inventory.csv
  03_comparison.csv
  04_summary.md
  05_dashboard.html
"""

import csv
import html
import json
import re
import sys
from decimal import Decimal
from pathlib import Path

import pypdf

ROOT = Path(__file__).resolve().parents[1]
PDF = Path(r"C:\Parkgroup Data\PR Inventory - Original Do NOT Use (3).pdf")
EVID = ROOT / "evidence"
OUT = ROOT / "deliverables"

PRICE_TOL = Decimal("0.01")
AREA_TOL = Decimal("0.01")
BIG_PRICE_TOL = Decimal("1.00")  # above this it is a real money difference, not rounding

ROW_RE = re.compile(
    r"^(?P<unit>\d{1,4})\s+(?P<type>STUDIO|1 BHK|2 BHK|3 BHK)\s+"
    r"(?P<amount>[\d,]+\.\d{2})\s+(?P<area>\d+\.\d+)\s+"
    r"(?P<status>Available|SOLD)\b(?P<rest>.*)$"
)
MONEY_RE = re.compile(r"([\d,]+\.\d{2})")


def money(s):
    return Decimal(s.replace(",", ""))


# --------------------------------------------------------------------------
# 1. Parse the PDF
# --------------------------------------------------------------------------
def parse_pdf():
    reader = pypdf.PdfReader(str(PDF))
    text = "\n".join(p.extract_text() for p in reader.pages)
    rows, notes_tail = [], []
    for raw in text.splitlines():
        line = raw.strip()
        m = ROW_RE.match(line)
        if not m:
            if line and not line.startswith(("Unit Type", "DISCLAIMER", "Park Properties",
                                            "M M / D D", "24,592,205.18")):
                notes_tail.append(line)
            continue
        rest = m.group("rest").strip()
        sold_price = None
        notes = ""
        mm = MONEY_RE.search(rest)
        if mm:
            sold_price = money(mm.group(1))
            notes = (rest[: mm.start()] + rest[mm.end():]).strip()
        else:
            notes = rest
        rows.append({
            "unit": m.group("unit"),
            "type": m.group("type"),
            "amount": money(m.group("amount")),
            "area": Decimal(m.group("area")),
            "status": m.group("status"),
            "sold_price": sold_price,
            "notes": notes,
        })
    return rows, notes_tail


# --------------------------------------------------------------------------
# 2. Load Odoo rows
# --------------------------------------------------------------------------
def load_odoo(path):
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        f = line.split("|")
        out[f[2]] = {
            "id": int(f[0]),
            "name": f[1],
            "unit": f[2],
            "unit_type": f[3],
            "bedrooms": int(f[4]),
            "area": Decimal(f[5]),
            "price": Decimal(f[6]),
            "sale_price": Decimal(f[7]),
            "state": f[8],
            "sale_lease": f[9],
            "active": f[10],
            "company_id": f[11],
            "write_date": f[12][:10],
            "code": f[13],
        }
    return out


def load_contracts(path):
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        f = line.split("|")
        out.setdefault(f[0], []).append({
            "id": int(f[1]), "name": f[2], "state": f[3],
            "sale_price": Decimal(f[5]), "total_paid": Decimal(f[6]),
            "plan_collected": Decimal(f[7]), "plan_outstanding": Decimal(f[8]),
            "payment_monitor_status": f[9], "eoi_receipt_state": f[10],
        })
    return out


TYPE_MAP = {"STUDIO": "studio", "1 BHK": "1br", "2 BHK": "2br", "3 BHK": "3br"}

# Flags are exact tokens. Substring matching would let SOLD_PRICE_DIFF match
# PRICE_DIFF, silently double-counting the two difference families.
PRICE_FLAGS = ("PRICE_DIFF_BIG", "PRICE_DIFF_ROUND")
SOLD_PRICE_FLAGS = ("SOLD_PRICE_DIFF_BIG", "SOLD_PRICE_DIFF_ROUND")


def has(flags, *names):
    """True if any of `names` is one of the flag tokens."""
    toks = set(flags.split(";")) if flags else set()
    return any(n in toks for n in names)


def norm_status(pdf_status, odoo_state):
    """Both sides reduced to sold / not-sold."""
    pdf_sold = pdf_status.strip().upper() == "SOLD"
    odoo_sold = odoo_state in ("sold", "booked")
    if pdf_sold and odoo_sold:
        return "match"
    if pdf_sold and not odoo_sold:
        return "pdf_sold_odoo_open"
    if not pdf_sold and odoo_sold:
        return "pdf_open_odoo_sold"
    return "match"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    raw, tail = parse_pdf()
    odoo = load_odoo(EVID / "odoo_units_raw.psv")
    contracts = load_contracts(EVID / "odoo_contracts.psv")

    # ---- raw PDF csv
    with (OUT / "01_raw_pdf_inventory.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["unit", "unit_type", "amount", "total_sqft", "status", "sold_price", "notes"])
        for r in raw:
            w.writerow([r["unit"], r["type"], f'{r["amount"]:.2f}', f'{r["area"]:.4f}',
                        r["status"],
                        f'{r["sold_price"]:.2f}' if r["sold_price"] is not None else "",
                        r["notes"]])
        w.writerow([])
        w.writerow(["TOTAL", "", f'{sum(r["amount"] for r in raw):.2f}', "", "", "", ""])

    # ---- odoo csv
    with (OUT / "02_odoo_inventory.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["odoo_id", "unit", "unit_type", "bedrooms", "area_sqft", "price",
                    "sale_price", "state", "sale_lease", "active", "write_date",
                    "property_code", "contracts", "contract_states", "payment_status"])
        for u in sorted(odoo.values(), key=lambda x: x["unit"]):
            cs = contracts.get(u["unit"], [])
            w.writerow([u["id"], u["unit"], u["unit_type"], u["bedrooms"], f'{u["area"]:.4f}',
                        f'{u["price"]:.2f}', f'{u["sale_price"]:.2f}', u["state"], u["sale_lease"],
                        u["active"], u["write_date"], u["code"],
                        "; ".join(c["name"] for c in cs),
                        "; ".join(c["state"] for c in cs),
                        "; ".join(c["payment_monitor_status"] for c in cs)])

    # ---- comparison csv
    pdf_units = {r["unit"]: r for r in raw}
    rows, flags = [], []
    for unit in sorted(set(pdf_units) | set(odoo), key=lambda x: (len(x), x)):
        p, o = pdf_units.get(unit), odoo.get(unit)
        rec = {
            "unit": unit,
            "in_pdf": "Y" if p else "N",
            "in_odoo": "Y" if o else "N",
            "pdf_type": p["type"] if p else "",
            "odoo_type": o["unit_type"] if o else "",
            "pdf_amount": f'{p["amount"]:.2f}' if p else "",
            "odoo_price": f'{o["price"]:.2f}' if o else "",
            "pdf_sold_price": f'{p["sold_price"]:.2f}' if p and p["sold_price"] is not None else "",
            "odoo_sale_price": f'{o["sale_price"]:.2f}' if o and o["sale_price"] else "",
            "pdf_area": f'{p["area"]:.4f}' if p else "",
            "odoo_area": f'{o["area"]:.4f}' if o else "",
            "pdf_status": p["status"] if p else "",
            "odoo_state": o["state"] if o else "",
            "status_match": "",
            "price_diff": "",
            "sold_price_diff": "",
            "area_diff": "",
            "type_match": "",
            "contracts": "",
            "payment_status": "",
            "pdf_notes": p["notes"] if p else "",
            "flags": "",
        }
        f = []
        if p and o:
            rec["status_match"] = norm_status(p["status"], o["state"])
            if rec["status_match"] != "match":
                f.append("STATUS_MISMATCH")
            d = p["amount"] - o["price"]
            rec["price_diff"] = f"{d:.2f}"
            if abs(d) > PRICE_TOL:
                f.append("PRICE_DIFF" + ("_BIG" if abs(d) > BIG_PRICE_TOL else "_ROUND"))
            if p["sold_price"] is not None and o["sale_price"]:
                sd = p["sold_price"] - o["sale_price"]
                rec["sold_price_diff"] = f"{sd:.2f}"
                if abs(sd) > PRICE_TOL:
                    f.append("SOLD_PRICE_DIFF" + ("_BIG" if abs(sd) > BIG_PRICE_TOL else "_ROUND"))
            elif p["sold_price"] is not None and not o["sale_price"]:
                f.append("PDF_SOLD_PRICE_MISSING_IN_ODOO")
            ad = p["area"] - o["area"]
            rec["area_diff"] = f"{ad:.4f}"
            if abs(ad) > AREA_TOL:
                f.append("AREA_DIFF")
            if TYPE_MAP.get(p["type"]) != o["unit_type"]:
                f.append("TYPE_MISMATCH")
            cs = contracts.get(unit, [])
            rec["contracts"] = "; ".join(c["name"] for c in cs)
            rec["payment_status"] = "; ".join(c["payment_monitor_status"] for c in cs)
            if o["state"] in ("sold", "booked") and not cs:
                f.append("SOLD_WITHOUT_CONTRACT")
            if cs and all(c["state"] == "cancelled" for c in cs):
                f.append("ONLY_CANCELLED_CONTRACT")
            if len(cs) > 1:
                f.append("MULTIPLE_CONTRACTS")
        elif p:
            f.append("PDF_ONLY")
        else:
            f.append("ODOO_ONLY")
        rec["flags"] = ";".join(f)
        rows.append(rec)
        if f:
            flags.append(rec)

    with (OUT / "03_comparison.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    # ---- summary md
    n_pdf, n_odoo = len(pdf_units), len(odoo)
    both = [r for r in rows if r["in_pdf"] == "Y" and r["in_odoo"] == "Y"]
    status_mismatch = [r for r in rows if r["status_match"] not in ("", "match")]
    price_diff = [r for r in rows if has(r["flags"], *PRICE_FLAGS)]
    sold_price_diff = [r for r in rows if has(r["flags"], *SOLD_PRICE_FLAGS)]
    area_diff = [r for r in rows if has(r["flags"], "AREA_DIFF")]
    type_mismatch = [r for r in rows if has(r["flags"], "TYPE_MISMATCH")]
    pdf_only = [r for r in rows if r["in_pdf"] == "Y" and r["in_odoo"] == "N"]
    odoo_only = [r for r in rows if r["in_pdf"] == "N" and r["in_odoo"] == "Y"]
    no_contract = [r for r in rows if has(r["flags"], "SOLD_WITHOUT_CONTRACT")]
    cancelled_only = [r for r in rows if has(r["flags"], "ONLY_CANCELLED_CONTRACT")]
    multi = [r for r in rows if has(r["flags"], "MULTIPLE_CONTRACTS")]
    pdf_total = sum(r["amount"] for r in raw)
    pdf_soldprice_rows = sum(1 for r in raw if r["sold_price"] is not None)
    pdf_declared_total = sum(r["sold_price"] for r in raw if r["sold_price"] is not None)
    odoo_total = sum(o["price"] for o in odoo.values())
    matched_total = sum(Decimal(r["pdf_amount"]) for r in both)

    stats = {
        "n_pdf": n_pdf, "n_odoo": n_odoo, "n_both": len(both),
        "n_pdf_only": len(pdf_only), "n_odoo_only": len(odoo_only),
        "n_status_mismatch": len(status_mismatch),
        "n_price_diff": len(price_diff),
        "n_sold_price_diff": len(sold_price_diff),
        "n_area_diff": len(area_diff),
        "n_type_mismatch": len(type_mismatch),
        "n_sold_without_contract": len(no_contract),
        "n_cancelled_only": len(cancelled_only),
        "n_multi_contract": len(multi),
        "pdf_total_amount": float(pdf_total),
        "odoo_total_price": float(odoo_total),
        "matched_pdf_total": float(matched_total),
        "pdf_declared_total": 24592205.18,
    }

    def unitlist(rs):
        return ", ".join(r["unit"] for r in rs) or "none"

    md = []
    md.append("# Park Residency — PDF inventory vs Odoo 19 (`sgc_mt_parkgroup`)\n")
    md.append(f"Source PDF: `PR Inventory - Original Do NOT Use (3).pdf` (footer date 10/26/2026), "
              f"{n_pdf} unit rows, sum of the *Amount* column **AED {pdf_total:,.2f}**.\n")
    md.append(f"Odoo: `property.details` where `project_id = 139` (Park Residency) — **{n_odoo} units**, "
              f"list-price total **AED {odoo_total:,.2f}**.\n")
    md.append(f"The PDF's own footer total, **AED {pdf_declared_total:,.2f}**, is the sum of its "
              f"*Sold Price* column ({pdf_soldprice_rows} rows), not the sum of *Amount* "
              f"(AED {pdf_total:,.2f}). It also sweeps in unit 510, which the PDF lists as *Available* "
              f"but still prices at 572,704.06, so the PDF total counts an unsold unit as sold value.\n")
    md.append("## Verdict\n")
    md.append(f"- **{len(status_mismatch)} status mismatches** — the two sides disagree on sold vs available.")
    md.append(f"- **{len(price_diff)} list-price differences**, of which "
              f"{sum(1 for r in price_diff if has(r['flags'], 'PRICE_DIFF_BIG'))} are material (> AED 1).")
    md.append(f"- **{len(sold_price_diff)} sold-price differences** on units the PDF marks SOLD.")
    md.append(f"- **{len(area_diff)} area difference{'' if len(area_diff) == 1 else 's'}** "
              f"(tolerance 0.01 sq ft).")
    md.append(f"- **{len(no_contract)} units flagged sold in Odoo carry no sale contract** "
              f"({unitlist(no_contract)}). Units 502 and 505 even carry the PDF's sold price in "
              f"`sale_price`, so the PDF figures reached Odoo without a contract ever being raised.")
    md.append(f"- **{len(pdf_only)} units in the PDF are missing from Odoo; "
              f"{len(odoo_only)} Odoo units are missing from the PDF** "
              f"(PDF covers {n_pdf}/{n_odoo} of the Odoo inventory).\n")
    md.append("## Detail — status mismatches\n")
    md.append("| Unit | PDF | Odoo | PDF sold price | Odoo sale price | Contract | Payment |")
    md.append("|---|---|---|---|---|---|---|")
    for r in status_mismatch:
        md.append(f"| {r['unit']} | {r['pdf_status']} | {r['odoo_state']} | "
                  f"{r['pdf_sold_price'] or '—'} | {r['odoo_sale_price'] or '—'} | "
                  f"{r['contracts'] or '—'} | {r['payment_status'] or '—'} |")
    md.append("")
    md.append("## Detail — list price (PDF Amount vs Odoo price)\n")
    md.append("| Unit | PDF Amount | Odoo price | Diff | Sold price PDF | Sold price Odoo | Sold diff |")
    md.append("|---|---|---|---|---|---|---|")
    for r in price_diff:
        md.append(f"| {r['unit']} | {r['pdf_amount']} | {r['odoo_price']} | {r['price_diff']} | "
                  f"{r['pdf_sold_price'] or '—'} | {r['odoo_sale_price'] or '—'} | {r['sold_price_diff'] or '—'} |")
    md.append("")
    md.append("## Detail — sold price differences\n")
    md.append("| Unit | PDF sold price | Odoo sale price | Diff | Contract |")
    md.append("|---|---|---|---|---|")
    for r in sold_price_diff:
        md.append(f"| {r['unit']} | {r['pdf_sold_price']} | {r['odoo_sale_price']} | "
                  f"{r['sold_price_diff']} | {r['contracts'] or '—'} |")
    md.append("")
    md.append("## Detail — other flags\n")
    for title, rs in [("In Odoo but not in the PDF", odoo_only),
                      ("In the PDF but not in Odoo", pdf_only),
                      ("Marked sold/booked in Odoo with no contract", no_contract),
                      ("Only a cancelled contract", cancelled_only),
                      ("More than one contract", multi),
                      ("Type mismatch", type_mismatch),
                      ("Area mismatch", area_diff)]:
        md.append(f"**{title}** ({len(rs)}): {unitlist(rs)}\n")
    md.append("## PDF notes carried in the source file\n")
    for r in raw:
        if r["notes"]:
            md.append(f"- Unit {r['unit']}: {r['notes']}")
    md.append("")
    md.append("## Files\n")
    md.append("- `01_raw_pdf_inventory.csv` — every row parsed out of the PDF")
    md.append("- `02_odoo_inventory.csv` — the Odoo side, with contract linkage")
    md.append("- `03_comparison.csv` — unit-by-unit match with flags")
    md.append("- `05_dashboard.html` — visual summary\n")
    (OUT / "04_summary.md").write_text("\n".join(md), encoding="utf-8")
    (OUT / "summary_stats.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")

    print(json.dumps(stats, indent=2))
    print("\nSTATUS:", unitlist(status_mismatch))
    print("PRICE:", unitlist(price_diff))
    print("SOLDPRICE:", unitlist(sold_price_diff))
    print("AREA:", unitlist(area_diff))
    print("PDFONLY:", unitlist(pdf_only))
    print("ODOOONLY:", unitlist(odoo_only))
    print("NOCONTRACT:", unitlist(no_contract))
    print("MULTI:", unitlist(multi))
    print("PDF_NOTES_TAIL:", tail)
    return stats


if __name__ == "__main__":
    sys.exit(0 if main() else 0)
