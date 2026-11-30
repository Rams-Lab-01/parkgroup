"""Write paid on the FULL payment<->invoice component around current in_process, one transaction."""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

from pgre_client import OdooClient  # noqa: E402

LIMIT = 300
c = OdooClient()
seed = {r["id"] for r in c.search_read("account.payment", [("state", "=", "in_process")],
                                       ["id"], limit=0)}
print("seed in_process:", sorted(seed))

seen, inv_seen, frontier = set(seed), set(), set(seed)
for hop in range(1, 8):
    rows = c.read("account.payment", sorted(frontier), ["reconciled_invoice_ids"])
    invs = {i for r in rows for i in (r.get("reconciled_invoice_ids") or [])} - inv_seen
    if not invs:
        break
    inv_seen |= invs
    sibs = c.search_read(
        "account.payment",
        [("reconciled_invoice_ids", "in", sorted(invs)), ("state", "in", ["paid", "in_process"])],
        ["id"], limit=0)
    new = {s["id"] for s in sibs} - seen
    seen |= new
    frontier = new
    print(f"hop {hop}: invoices +{len(invs)} (total {len(inv_seen)}), payments +{len(new)} (total {len(seen)})")
    if not new:
        break

print("COMPONENT:", len(seen), "payments,", len(inv_seen), "invoices")
if len(seen) > LIMIT:
    print("ABORT: component too large for a safe single write")
    sys.exit(1)

c.execute_kw("account.payment", "action_validate", [sorted(seen)])
for wait in (0, 3, 10):
    if wait:
        time.sleep(wait)
    states = {r["id"]: r["state"] for r in c.read("account.payment", sorted(seen), ["state"])}
    bad = {i: s for i, s in states.items() if s != "paid"}
    left = c.search_read("account.payment", [("state", "=", "in_process")], ["id"], limit=0)
    print(f"after +{wait}s: write_set_not_paid={len(bad)} {bad} | total_in_process={len(left)} ids={[r['id'] for r in left]}")
