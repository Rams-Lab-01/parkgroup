"""Compute the full payment<->invoice connected component around in_process payments."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

from pgre_client import OdooClient  # noqa: E402

c = OdooClient()
seed = {r["id"] for r in c.search_read("account.payment", [("state", "=", "in_process")],
                                       ["id"], limit=0)}
print("seed in_process:", sorted(seed))

seen = set(seed)
inv_seen = set()
frontier = set(seed)
for hop in range(1, 6):
    rows = c.read("account.payment", sorted(frontier), ["reconciled_invoice_ids"])
    invs = {i for r in rows for i in (r.get("reconciled_invoice_ids") or [])} - inv_seen
    if not invs:
        print(f"hop {hop}: no new invoices -- closure complete")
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

print("COMPONENT SIZE:", len(seen))
print("INVOICES IN COMPONENT:", len(inv_seen))
