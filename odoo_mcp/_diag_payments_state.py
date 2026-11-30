"""Read-only: inventory account.payment states on pgre.odoo.com."""
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

from pgre_client import OdooClient  # noqa: E402

c = OdooClient()
info = c.about()
print("CONNECTED", info["url"], info["db"], "uid=", info["uid"],
      "v=", info["server_version"], "transport=", info["transport"])
print("USER", (info["user"] or {}).get("name"), (info["user"] or {}).get("login"))
print("COMPANY", (info["company"] or {}).get("name"))

meta = c.fields_get("account.payment", ["string", "selection", "readonly", "store", "compute", "depends"])
st = meta.get("state", {})
print("\nSTATE FIELD:", json.dumps({k: st.get(k) for k in ("string", "selection", "readonly", "store", "compute", "depends")}, default=str))

states = [s[0] for s in (st.get("selection") or [])]
counts = {}
for s in states:
    counts[s] = c.search_count("account.payment", [("state", "=", s)])
print("\nCOUNTS BY STATE:", json.dumps(counts))

rows = c.search_read(
    "account.payment",
    [("state", "=", "in_process")],
    ["name", "partner_id", "amount", "currency_id", "date", "journal_id",
     "company_id", "payment_type", "partner_type", "move_id", "is_matched"],
    limit=10, order="amount asc, id asc",
)
print("\nIN_PROCESS sample (smallest amounts first):")
for r in rows:
    print(json.dumps(r, default=str))
