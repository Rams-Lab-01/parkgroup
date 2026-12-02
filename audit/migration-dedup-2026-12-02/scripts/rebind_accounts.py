"""Point the sync's account bindings at the Odoo account whose name equals PGRE's (owner: pair by name, not binding).

REBIND (json, built from the binding table + PGRE accounts): [{binding, pgre, from, to, name, co}, ...]. Entries with
"to" are re-pointed (asserts the binding still holds "from" and the target's name equals PGRE's). The one spelling
variant 'Cash Decca - PBR1' (single-company account of PRED) is renamed to PGRE's 'Cash Decca - PBR 1'. Accounts PGRE
has but Odoo lacks are listed, not created. Run in `odoo shell`; rolls back unless COMMIT=1.
"""
import json
import os
import re

su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids})  # noqa: F821
ak = lambda n: re.sub(r"\s+", " ", (n or "").strip().lower())
B, A = su["pgre.sync.binding"], su["account.account"]
n = 0
for p in json.load(open(os.environ.get("REBIND", "/tmp/rebind.json"))):
    b = B.browse(p["binding"])
    assert b.model == "account.account" and b.pgre_id == p["pgre"] and b.vps_id == p["from"], p
    if p.get("to"):
        t = A.browse(p["to"])
        assert ak(t.name) == ak(p["name"]) and p["co"] in t.company_ids.ids, (p, t.name)
        b.vps_id = t.id
        n += 1
    elif p["name"] == "Cash Decca - PBR 1":
        a = A.browse(p["from"])
        assert a.name == "Cash Decca - PBR1" and a.company_ids.ids == [p["co"]], (a.name, a.company_ids.ids)
        a.name = p["name"]
        print("renamed", a.id, "to", p["name"])
    else:
        print("not in Odoo, left for review:", p["name"], "company", p["co"])
su.flush_all()
print("bindings re-pointed", n)
if os.environ.get("COMMIT") == "1":
    su.cr.commit()
    print("COMMITTED")
else:
    su.cr.rollback()
    print("ROLLED BACK")
