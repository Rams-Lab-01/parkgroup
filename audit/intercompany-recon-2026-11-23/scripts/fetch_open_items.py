"""Export every open (unreconciled) AR/AP journal item from both systems."""
from __future__ import annotations

import csv
from pathlib import Path

from clients import pgre, sgc

OUT = Path(__file__).resolve().parent.parent / "evidence"
OUT.mkdir(parents=True, exist_ok=True)

FIELDS = [
    "id", "move_id", "date", "date_maturity", "name", "ref", "partner_id",
    "company_id", "account_id", "journal_id", "debit", "credit", "balance",
    "amount_residual", "reconciled", "full_reconcile_id",
]


def main() -> None:
    domain = [
        ["parent_state", "=", "posted"],
        ["account_id.account_type", "in", ["asset_receivable", "liability_payable"]],
        ["amount_residual", "!=", 0],
    ]
    for label, factory in (("pgre", pgre), ("sgc", sgc)):
        c = factory()
        rows = c.execute_kw(
            "account.move.line", "search_read", [domain],
            {"fields": FIELDS, "limit": 50000, "order": "company_id, partner_id, date"},
        )
        out = []
        for r in rows:
            out.append({
                "id": r["id"],
                "move": r["move_id"][1] if r["move_id"] else "",
                "date": r["date"] or "",
                "due": r["date_maturity"] or "",
                "label": (r["name"] or "").strip(),
                "ref": (r["ref"] or "").strip(),
                "partner_id": r["partner_id"][0] if r["partner_id"] else None,
                "partner": r["partner_id"][1] if r["partner_id"] else "",
                "company_id": r["company_id"][0] if r["company_id"] else None,
                "company": r["company_id"][1] if r["company_id"] else "",
                "account": r["account_id"][1] if r["account_id"] else "",
                "journal": r["journal_id"][1] if r["journal_id"] else "",
                "debit": round(r["debit"] or 0, 2),
                "credit": round(r["credit"] or 0, 2),
                "balance": round(r["balance"] or 0, 2),
                "residual": round(r["amount_residual"] or 0, 2),
                "reconciled": r["reconciled"],
                "full_reconcile": r["full_reconcile_id"][1] if r["full_reconcile_id"] else "",
            })
        path = OUT / f"open_items_{label}.csv"
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(out[0].keys()))
            w.writeheader()
            w.writerows(out)
        print(f"{label}: {len(out):,} open items | residual {sum(x['residual'] for x in out):,.2f} -> {path.name}")


if __name__ == "__main__":
    main()
