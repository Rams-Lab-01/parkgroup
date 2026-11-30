"""ONE test update: set a single in_process account.payment to paid (action_validate)."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

from pgre_client import OdooClient  # noqa: E402

FIELDS = ["name", "partner_id", "amount", "currency_id", "date", "journal_id",
          "state", "move_id", "is_matched", "payment_type", "partner_type"]

c = OdooClient()

# Prefer an obviously-test partner, else the smallest in_process payment.
cands = c.search_read("account.payment",
                      [("state", "=", "in_process"), ("partner_id.name", "=ilike", "%test%")],
                      FIELDS, limit=1, order="amount asc")
picked_by = "partner-name match 'test'"
if not cands:
    cands = c.search_read("account.payment", [("state", "=", "in_process")],
                          FIELDS, limit=1, order="amount asc")
    picked_by = "smallest amount among in_process"
p = cands[0]
print("PICKED BY:", picked_by)
print("BEFORE:", json.dumps(p, default=str))

# Odoo 18 native 'Mark as Paid' action (account.payment.action_validate -> state='paid').
c.execute_kw("account.payment", "action_validate", [[p["id"]]])

after = c.read("account.payment", [p["id"]], FIELDS)[0]
print("AFTER :", json.dumps(after, default=str))
print("RESULT:", "PAID OK" if after["state"] == "paid" else f"NOT PAID ({after['state']})")
