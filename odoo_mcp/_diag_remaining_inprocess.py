"""Diagnose remaining in_process payments after the bulk update."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

from pgre_client import OdooClient  # noqa: E402

c = OdooClient()
rows = c.search_read(
    "account.payment",
    [("state", "=", "in_process")],
    ["name", "state", "partner_id", "amount", "date", "journal_id", "move_id",
     "is_matched", "outstanding_account_id", "reconciled_invoice_ids",
     "reconciled_bill_ids", "payment_type"],
    limit=0, order="id asc")
print("IN_PROCESS NOW:", len(rows))
for r in rows:
    mid = r["move_id"][0] if r["move_id"] else None
    mv = c.read("account.move", [mid], ["name", "state", "payment_state"])[0] if mid else {}
    lines = []
    if mid:
        lines = c.search_read(
            "account.move.line",
            [("move_id", "=", mid)],
            ["account_id", "name", "debit", "credit", "amount_residual",
             "reconciled", "full_reconcile_id", "display_type"],
            limit=0)
    inv_states = []
    for inv in (r.get("reconciled_invoice_ids") or [])[:5]:
        inv_states.append(c.read("account.move", [inv], ["name", "payment_state"])[0])
    print("\nPAYMENT", json.dumps({k: r[k] for k in
          ("id", "name", "state", "amount", "is_matched", "payment_type",
           "outstanding_account_id", "journal_id")}, default=str))
    print("  MOVE", json.dumps(mv, default=str))
    for l in lines:
        print("  LINE", json.dumps(l, default=str))
    if inv_states:
        print("  INVOICES", json.dumps(inv_states, default=str))
