"""Analyze liquidity residuals: current in_process vs a sample of paid payments."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

from pgre_client import OdooClient  # noqa: E402

c = OdooClient()


def show(pid):
    p = c.read("account.payment", [pid], ["name", "state", "amount", "is_matched",
                                          "payment_method_line_id", "move_id", "partner_id"])[0]
    mid = p["move_id"][0]
    pm_line = p["payment_method_line_id"][0] if p.get("payment_method_line_id") else None
    pm = c.read("account.payment.method.line", [pm_line], ["name", "payment_account_id"])[0] if pm_line else {}
    lines = c.search_read("account.move.line", [("move_id", "=", mid)],
                          ["account_id", "debit", "credit", "amount_residual", "reconciled"],
                          limit=0)
    print(json.dumps({"payment": p, "method": pm, "lines": lines}, default=str))


print("=== CURRENT IN_PROCESS ===")
for r in c.search_read("account.payment", [("state", "=", "in_process")], ["id"], limit=0, order="id asc"):
    show(r["id"])

print("\n=== SAMPLE PAID (same journal, small amounts) ===")
for r in c.search_read("account.payment", [("state", "=", "paid"), ("journal_id", "=", 181)],
                       ["id"], limit=3, order="amount asc"):
    show(r["id"])
