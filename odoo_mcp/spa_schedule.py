"""SPA payment-schedule extractor (read-only) for pgre.odoo.com.

The SPA document (attached to the crm.lead at the SPA stage) is the binding
schedule. Section "7. Payment Schedule" carries: SN, Installment, %age,
Instalment Date, Amount -- plus the Purchase Price and Other Charges.

This module locates the SPA PDF for a lead, extracts that table, and validates
that the percentages sum to ~100% and the amounts sum to the purchase price.
"""
from __future__ import annotations
import base64, io, re, sys

sys.path.insert(0, r"C:\Parkgroup Data\odoo_mcp")
from dotenv import load_dotenv  # noqa: E402
load_dotenv(r"C:\Parkgroup Data\odoo_mcp\.env")
from pgre_client import OdooClient  # noqa: E402
import pypdf  # noqa: E402

_NUM = r"([\d,]+\.\d{2})"
_ROW = re.compile(
    r"Installment\s+(\d+)\s*\n%\s*\n([\d.]+)\s*\n%\s*\n(\d{4}-\d{2}-\d{2})\s*\n" + _NUM,
    re.I,
)


def spa_attachments(c: OdooClient) -> dict[int, dict]:
    """lead_id -> first SPA pdf attachment (name ilike 'SPA%%')."""
    atts = c.search_read("ir.attachment",
                         [("res_model", "=", "crm.lead"), ("mimetype", "=", "application/pdf"),
                          ("name", "ilike", "SPA%")],
                         ["id", "name", "res_id"], limit=0, order="id desc")
    out = {}
    for a in atts:
        out.setdefault(a["res_id"], a)
    return out


def parse_schedule(text: str) -> dict:
    m = re.search(r"Purchase Price:\s*\n?\s*" + _NUM, text)
    purchase = float(m.group(1).replace(",", "")) if m else None
    rows = []
    for sn, pct, due, amt in _ROW.findall(text):
        rows.append({
            "sn": int(sn),
            "pct": float(pct),
            "due_date": due,
            "amount": float(amt.replace(",", "")),
        })
    rows.sort(key=lambda r: r["sn"])
    return {"purchase_price": purchase, "rows": rows}


def fetch_pdf_text(c: OdooClient, att_id: int) -> str:
    data = c.read("ir.attachment", [att_id], ["datas"])[0]["datas"]
    raw = base64.b64decode(data) if data else b""
    r = pypdf.PdfReader(io.BytesIO(raw))
    return "\n".join((p.extract_text() or "") for p in r.pages)


def main():
    c = OdooClient()
    spa_stage = c.search_count("crm.lead", [("stage_id", "=", 8)])
    leads = c.search_read("crm.lead", [("stage_id", "=", 8)], ["id","name","partner_id","property_id"], limit=0)
    atts = spa_attachments(c)
    have = sum(1 for l in leads if l["id"] in atts)
    print(f"SPA-stage leads: {spa_stage}; with SPA pdf attachment: {have}; missing: {spa_stage-have}")

    # sample extraction + validation
    samples = [699, 698, 293]
    for lid in samples:
        a = atts.get(lid)
        if not a:
            print(f"\nlead {lid}: NO SPA pdf"); continue
        txt = fetch_pdf_text(c, a["id"])
        s = parse_schedule(txt)
        rows = s["rows"]
        ps = sum(r["pct"] for r in rows)
        amt = sum(r["amount"] for r in rows)
        print(f"\nlead {lid}  att '{a['name']}'  rows={len(rows)}  sum%={ps:.2f}  sum_amt={amt:,.2f}  purchase={s['purchase_price']}")
        for r in rows[:6]:
            print("   ", r)
        print("    ...")
        for r in rows[-3:]:
            print("   ", r)


if __name__ == "__main__":
    main()
