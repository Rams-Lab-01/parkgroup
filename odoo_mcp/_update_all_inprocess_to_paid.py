"""Bulk update: set ALL remaining in_process account.payments to paid (action_validate).

Saves a before-snapshot to _paid_batch_2026-11-24.json so the batch can be audited/reverted.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

from pgre_client import OdooClient  # noqa: E402

FIELDS = ["name", "partner_id", "amount", "currency_id", "date", "journal_id", "state", "move_id"]
SNAPSHOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_paid_batch_2026-11-24.json")

c = OdooClient()

rows = c.search_read("account.payment", [("state", "=", "in_process")], FIELDS,
                     limit=0, order="id asc")
print("BEFORE in_process count:", len(rows))

with open(SNAPSHOT, "w", encoding="utf-8") as fh:
    json.dump(rows, fh, indent=1, default=str, ensure_ascii=False)
print("snapshot written:", SNAPSHOT)

ids = [r["id"] for r in rows]
CHUNK = 40
failures = []
for i in range(0, len(ids), CHUNK):
    chunk = ids[i:i + CHUNK]
    try:
        c.execute_kw("account.payment", "action_validate", [chunk])
        print(f"chunk {i // CHUNK + 1}: {len(chunk)} payments -> paid")
    except Exception as exc:  # keep going, report at end
        failures.append({"ids": chunk, "error": str(exc)[:500]})
        print(f"chunk {i // CHUNK + 1}: FAILED", str(exc)[:300])

after = {r["id"]: r["state"] for r in c.read("account.payment", ids, ["state"])}
still = {i: s for i, s in after.items() if s != "paid"}

print("\nUPDATED:", len(ids) - len(still), "/", len(ids))
if still:
    print("NOT PAID:", json.dumps(still))

print("\nSTATE COUNTS NOW:")
for s in ("draft", "in_process", "paid", "canceled", "rejected"):
    print(f"  {s}: {c.search_count('account.payment', [('state', '=', s)])}")
