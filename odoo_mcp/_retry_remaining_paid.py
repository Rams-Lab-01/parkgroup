"""Retry: force the 7 remaining in_process payments to paid, then verify stability."""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

from pgre_client import OdooClient  # noqa: E402

c = OdooClient()
ids = [r["id"] for r in c.search_read("account.payment", [("state", "=", "in_process")],
                                      ["id"], limit=0, order="id asc")]
print("TARGETS:", ids)

# show payment-method liquidity account context
for pid in ids:
    p = c.read("account.payment", [pid], ["name", "payment_method_line_id", "outstanding_account_id"])[0]
    pm = c.read("account.payment.method.line", [p["payment_method_line_id"][0]],
                ["name", "payment_account_id"])[0] if p.get("payment_method_line_id") else {}
    print(pid, p["name"], "| pm:", pm)

c.execute_kw("account.payment", "action_validate", [ids])
first = {r["id"]: r["state"] for r in c.read("account.payment", ids, ["state"])}
print("IMMEDIATELY AFTER:", json.dumps(first))
time.sleep(5)
second = {r["id"]: r["state"] for r in c.read("account.payment", ids, ["state"])}
print("AFTER 5s        :", json.dumps(second))
print("STABLE PAID:", all(s == "paid" for s in second.values()), "| total in_process:",
      c.search_count("account.payment", [("state", "=", "in_process")]))
