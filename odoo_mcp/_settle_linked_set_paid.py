"""Write paid on the full linked set in ONE transaction, then verify settle."""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

from pgre_client import OdooClient  # noqa: E402

c = OdooClient()
inproc = [r["id"] for r in c.search_read("account.payment", [("state", "=", "in_process")],
                                         ["id"], limit=0)]
# include the payments that flipped in the prior round (still 'paid' now)
extra = [136, 296, 3085, 3086, 3088, 3184, 3191]
ids = sorted(set(inproc) | {i for i in extra if i not in inproc})
print("WRITING PAID ON:", ids)
c.execute_kw("account.payment", "action_validate", [ids])
for attempt in (0, 3, 10):
    if attempt:
        time.sleep(attempt)
    states = {r["id"]: r["state"] for r in c.read("account.payment", ids, ["state"])}
    bad = {i: s for i, s in states.items() if s != "paid"}
    print(f"check after +{attempt}s: not_paid={bad} | total in_process={c.search_count('account.payment', [('state', '=', 'in_process')])}")

both = sorted(set(inproc) | set(extra))
print("UNION SIZE:", len(both))
