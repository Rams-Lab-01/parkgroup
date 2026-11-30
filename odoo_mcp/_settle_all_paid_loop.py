"""Settle all in_process payments to paid, including paid siblings on shared invoices.

Loop: take in_process payments -> collect their linked invoices -> include every
paid/in_process payment on those invoices -> write paid -> re-check. Converges.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

from pgre_client import OdooClient  # noqa: E402

c = OdooClient()


def in_process():
    return c.search_read("account.payment", [("state", "=", "in_process")],
                         ["id", "reconciled_invoice_ids"], limit=0)


for round_no in range(1, 8):
    rows = in_process()
    if not rows:
        print("ROUND", round_no, ": 0 in_process -- done")
        break
    inv_ids = sorted({i for r in rows for i in (r.get("reconciled_invoice_ids") or [])})
    ids = {r["id"] for r in rows}
    if inv_ids:
        siblings = c.search_read(
            "account.payment",
            [("reconciled_invoice_ids", "in", inv_ids), ("state", "in", ["paid", "in_process"])],
            ["id"], limit=0)
        ids |= {s["id"] for s in siblings}
    ids = sorted(ids)
    print(f"ROUND {round_no}: in_process={len(rows)} invoices={len(inv_ids)} writing paid on {len(ids)} payments")
    c.execute_kw("account.payment", "action_validate", [ids])
    time.sleep(2)
    states = {r["id"]: r["state"] for r in c.read("account.payment", ids, ["state"])}
    bad = {i: s for i, s in states.items() if s != "paid"}
    left = c.search_count("account.payment", [("state", "=", "in_process")])
    print(f"  after round {round_no}: write_set_not_paid={bad} | total_in_process={left}")

print("\nFINAL STATE COUNTS:")
for s in ("draft", "in_process", "paid", "canceled", "rejected"):
    print(f"  {s}: {c.search_count('account.payment', [('state', '=', s)])}")
