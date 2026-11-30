"""Export posted invoices, bills and refunds from both systems."""
from __future__ import annotations

import csv
from pathlib import Path

from clients import pgre, sgc

OUT = Path(__file__).resolve().parent.parent / "evidence"
OUT.mkdir(parents=True, exist_ok=True)

TYPES = ["out_invoice", "out_refund", "in_invoice", "in_refund"]
FIELDS = [
    "id", "name", "move_type", "partner_id", "company_id", "invoice_date", "date",
    "invoice_date_due", "amount_total", "amount_residual", "payment_state", "ref",
    "journal_id",
]


def main() -> None:
    for label, factory in (("pgre", pgre), ("sgc", sgc)):
        c = factory()
        rows = c.execute_kw(
            "account.move",
            "search_read",
            [[["move_type", "in", TYPES], ["state", "=", "posted"]]],
            {"fields": FIELDS, "limit": 20000, "order": "company_id, name"},
        )
        out = []
        for r in rows:
            out.append({
                "id": r["id"],
                "name": r["name"],
                "move_type": r["move_type"],
                "company_id": r["company_id"][0], "company": r["company_id"][1],
                "partner_id": r["partner_id"][0] if r["partner_id"] else None,
                "partner": r["partner_id"][1] if r["partner_id"] else "",
                "invoice_date": r["invoice_date"] or "",
                "date": r["date"] or "",
                "due": r["invoice_date_due"] or "",
                "amount_total": round(r["amount_total"] or 0, 2),
                "residual": round(r["amount_residual"] or 0, 2),
                "payment_state": r["payment_state"] or "",
                "ref": (r["ref"] or "").strip(),
                "journal": r["journal_id"][1] if r["journal_id"] else "",
            })
        path = OUT / f"moves_{label}.csv"
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(out[0].keys()))
            w.writeheader()
            w.writerows(out)
        print(f"{label}: {len(out):,} posted invoices/bills/refunds -> {path.name}")


if __name__ == "__main__":
    main()
