"""Extract partner-level AR/AP statement totals from both Odoo systems.

One row per company + partner + account (account type is resolved from
account.account). Balance and residual are signed: receivable positive,
payable negative.
"""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path

from clients import pgre, sgc

OUT = Path(__file__).resolve().parent.parent / "evidence"
OUT.mkdir(parents=True, exist_ok=True)

DOMAIN = [
    ["parent_state", "=", "posted"],
    ["account_id.account_type", "in", ["asset_receivable", "liability_payable"]],
    ["partner_id", "!=", False],
]
FIELDS = [
    "partner_id",
    "company_id",
    "account_id",
    "balance:sum",
    "amount_residual:sum",
    "debit:sum",
    "credit:sum",
    "id:count",
]
GROUPBY = ["company_id", "partner_id", "account_id"]


def fetch_all(client) -> list[dict]:
    rows: list[dict] = []
    offset = 0
    page = 500
    while True:
        chunk = client.execute_kw(
            "account.move.line",
            "read_group",
            [DOMAIN, FIELDS, GROUPBY],
            {"lazy": False, "limit": page, "offset": offset},
        )
        rows.extend(chunk)
        if len(chunk) < page:
            break
        offset += page
    return rows


def account_types(client) -> dict[int, str]:
    rows = client.execute_kw(
        "account.account", "search_read", [[]],
        {"fields": ["id", "account_type"], "limit": 10000},
    )
    return {r["id"]: r["account_type"] for r in rows}


def main() -> None:
    for label, factory in (("pgre", pgre), ("sgc", sgc)):
        client = factory()
        types = account_types(client)
        rows = fetch_all(client)
        out = []
        for r in rows:
            aid = r["account_id"][0] if r["account_id"] else None
            out.append(
                {
                    "company_id": r["company_id"][0] if r["company_id"] else None,
                    "company": r["company_id"][1] if r["company_id"] else "",
                    "partner_id": r["partner_id"][0] if r["partner_id"] else None,
                    "partner": r["partner_id"][1] if r["partner_id"] else "",
                    "account_id": aid,
                    "account": r["account_id"][1] if r["account_id"] else "",
                    "account_type": types.get(aid, ""),
                    "balance": round(r["balance"] or 0, 2),
                    "residual": round(r["amount_residual"] or 0, 2),
                    "debit": round(r["debit"] or 0, 2),
                    "credit": round(r["credit"] or 0, 2),
                    "lines": r["id"],
                }
            )
        path = OUT / f"partner_balances_{label}.csv"
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(out[0].keys()))
            w.writeheader()
            w.writerows(out)

        ar = sum(x["residual"] for x in out if x["account_type"] == "asset_receivable")
        ap = sum(x["residual"] for x in out if x["account_type"] == "liability_payable")
        print(f"{label}: {len(out)} rows | AR {ar:,.2f} | AP {ap:,.2f} | net {ar+ap:,.2f}")
        (OUT / f"partner_balances_{label}.json").write_text(
            json.dumps(out, indent=1), encoding="utf-8"
        )


if __name__ == "__main__":
    main()
