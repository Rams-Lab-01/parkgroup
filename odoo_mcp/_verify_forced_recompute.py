"""Force ORM recompute of payment.state/is_matched (no data writes) and verify stability."""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

from pgre_client import OdooClient  # noqa: E402

ACCOUNTS = [2703, 2706]
c = OdooClient()
mids = sorted({l["move_id"][0] for l in c.search_read(
    "account.move.line", [("account_id", "in", ACCOUNTS)], ["move_id"], limit=0)})
pays = c.search_read("account.payment", [("move_id", "in", mids), ("state", "in", ["paid", "in_process"])],
                     ["id", "name", "is_matched"], limit=0)
ids = [p["id"] for p in pays]
print("payments:", len(ids), "| in_process now:",
      c.search_count("account.payment", [("state", "=", "in_process")]))

line_ids = [l["id"] for l in c.search_read("account.move.line", [("move_id", "in", mids)],
                                           ["id"], limit=0)]
# mark amount_residual modified -> ORM recomputes dependent stored fields (state, is_matched)
c.execute_kw("account.move.line", "modified", [line_ids, ["amount_residual"]])
time.sleep(3)

rows = c.read("account.payment", ids, ["name", "state", "is_matched"])
bad = {r["name"]: r["state"] for r in rows if r["state"] != "paid"}
unmatched = [r["name"] for r in rows if not r["is_matched"]]
print("AFTER FORCED RECOMPUTE:")
print("  not paid:", bad or "none")
print("  is_matched false:", len(unmatched), unmatched[:10])
print("  total in_process:", c.search_count("account.payment", [("state", "=", "in_process")]))

# sample invoice states for these payments
inv_ids = sorted({i for p in c.search_read("account.payment", ids, ["reconciled_invoice_ids"], limit=0)
                  for i in (p.get("reconciled_invoice_ids") or [])})
if inv_ids:
    inv = c.read("account.move", inv_ids[:10], ["name", "payment_state", "amount_residual"])
    print("  sample invoices:", json.dumps(inv, default=str))
