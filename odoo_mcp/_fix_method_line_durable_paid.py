"""Durable fix part 2: move ML237 payments to journal 181's proper method line (273),
which recomputes outstanding_account to 2645, then force ORM recompute and verify.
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
targets = c.search_read("account.payment",
                        [("payment_method_line_id", "=", 237), ("state", "in", ["in_process", "paid", "draft"])],
                        ["id", "name"], limit=0)
ids = [t["id"] for t in targets]
print("REASSIGN 237 -> 273:", len(ids), "payments")

c.execute_kw("account.payment", "write", [ids, {"payment_method_line_id": 273}])
out = c.read("account.payment", ids, ["outstanding_account_id"])
from collections import Counter
print("outstanding after reassign:", Counter(str(r["outstanding_account_id"]) for r in out))

c.execute_kw("account.payment", "action_validate", [ids])
time.sleep(2)
rows = c.read("account.payment", ids, ["name", "state", "is_matched"])
print("after validate: not_paid=", [r["name"] for r in rows if r["state"] != "paid"],
      "| is_matched_false=", sum(1 for r in rows if not r["is_matched"]),
      "| total_in_process=", c.search_count("account.payment", [("state", "=", "in_process")]))

# Force a genuine ORM recompute of state/is_matched via dependency invalidation.
mids = [r["move_id"][0] for r in c.read("account.payment", ids, ["move_id"]) if r["move_id"]]
line_ids = [l["id"] for l in c.search_read("account.move.line", [("move_id", "in", mids)], ["id"], limit=0)]
c.execute_kw("account.move.line", "modified", [line_ids, ["amount_residual"]])
time.sleep(3)
rows = c.read("account.payment", ids, ["name", "state", "is_matched"])
bad = [r["name"] for r in rows if r["state"] != "paid"]
print("AFTER FORCED RECOMPUTE:")
print("  not_paid:", bad or "none")
print("  is_matched_false:", sum(1 for r in rows if not r["is_matched"]))
print("  total_in_process:", c.search_count("account.payment", [("state", "=", "in_process")]))
print("FINAL COUNTS:", json.dumps({s: c.search_count("account.payment", [("state", "=", s)])
      for s in ("draft", "in_process", "paid", "canceled", "rejected")}))
