"""Read-only probe: merge wizard availability + partner 3001 context before merging."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load_env() -> None:
    for line in (HERE / ".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


load_env()
sys.path.insert(0, str(HERE))
from pgre_client import get_client  # noqa: E402

c = get_client()

wiz_fields = c.fields_get("base.partner.merge.automatic.wizard",
                          ["string", "type", "relation", "required"])
print("wizard fields:", json.dumps(wiz_fields, ensure_ascii=False))

p3001 = c.read("res.partner", [3001], ["id", "name", "active", "is_company", "parent_id",
                                      "company_id", "user_ids",
                                      "customer_rank", "supplier_rank", "create_date",
                                      "write_date", "email", "phone"])[0]
print("\n3001:", json.dumps(p3001, ensure_ascii=False, default=str))

moves = c.search_read("account.move",
                      [("partner_id", "=", 3001)],
                      ["id", "name", "state", "move_type", "amount_total", "date",
                       "journal_id", "reversed_entry_id"],
                      limit=50)
print("\n3001 moves:", json.dumps(moves, ensure_ascii=False, default=str))

lines = c.read("account.move.line", c.search_ids("account.move.line",
                                                 [("partner_id", "=", 3001)], limit=100),
               ["id", "move_id", "account_id", "debit", "credit", "reconciled",
                "full_reconcile_id", "display_type"])
print("\n3001 lines:", json.dumps(lines, ensure_ascii=False, default=str))

# company / user / employee links that could block or complicate the merge
for model, domain, fields in (
        ("res.company", [("partner_id", "=", 3001)], ["id", "name"]),
        ("res.users", [("partner_id", "=", 3001)], ["id", "login"]),
        ("hr.employee", [("work_contact_id", "=", 3001)], ["id", "name"]),
):
    try:
        print(f"\n{model}:", json.dumps(c.search_read(model, domain, fields, limit=20),
                                        ensure_ascii=False, default=str))
    except Exception as exc:
        print(f"\n{model}: ERR {exc}")
