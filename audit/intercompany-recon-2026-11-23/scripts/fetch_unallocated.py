"""Export AR/AP balances that carry no partner (the unallocated bridge)."""
from __future__ import annotations

import csv
from pathlib import Path

from clients import pgre, sgc

OUT = Path(__file__).resolve().parent.parent / "evidence"
OUT.mkdir(parents=True, exist_ok=True)


def main() -> None:
    domain = [
        ["parent_state", "=", "posted"],
        ["account_id.account_type", "in", ["asset_receivable", "liability_payable"]],
        ["partner_id", "=", False],
    ]
    for label, factory in (("pgre", pgre), ("sgc", sgc)):
        c = factory()
        types = {r["id"]: r["account_type"] for r in c.execute_kw(
            "account.account", "search_read", [[]],
            {"fields": ["id", "account_type"], "limit": 10000})}
        rows = []
        offset = 0
        while True:
            chunk = c.execute_kw(
                "account.move.line", "read_group",
                [domain, ["company_id", "account_id", "journal_id", "balance:sum", "amount_residual:sum", "id:count"],
                 ["company_id", "account_id", "journal_id"]],
                {"lazy": False, "limit": 500, "offset": offset},
            )
            rows.extend(chunk)
            if len(chunk) < 500:
                break
            offset += 500
        out = []
        for r in rows:
            out.append({
                "company": r["company_id"][1],
                "account": r["account_id"][1],
                "account_type": types.get(r["account_id"][0], ""),
                "journal": r["journal_id"][1] if r["journal_id"] else "",
                "balance": round(r["balance"] or 0, 2),
                "residual": round(r["amount_residual"] or 0, 2),
                "lines": r["id"],
            })
        path = OUT / f"unallocated_{label}.csv"
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(out[0].keys()))
            w.writeheader()
            w.writerows(out)
        ar = sum(x["residual"] for x in out if x["account_type"] == "asset_receivable")
        ap = sum(x["residual"] for x in out if x["account_type"] == "liability_payable")
        print(f"{label}: {len(out)} groups | AR {ar:,.2f} | AP {ap:,.2f} -> {path.name}")


if __name__ == "__main__":
    main()
