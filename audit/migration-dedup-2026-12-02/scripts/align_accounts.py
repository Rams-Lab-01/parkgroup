"""Give Odoo the account names PGRE uses (acct_changes.json from the read-only planning step).
rename: a single Odoo account (used by one company only) whose name differs from PGRE's only in spaces/hyphens.
create: an account PGRE uses that the Odoo company lacks, with PGRE's code, type and reconcile flag (skipped when the
code is taken in that company, or for cash accounts, which need a journal). Run in odoo shell; COMMIT=1 to keep.
"""
import json, os
su = env(su=True)  # noqa: F821
J = json.load(open(os.environ.get("ACCT", "/tmp/acct_changes.json")))
SKIP_CODES = {(58, "220011"), (58, "700002")}
for oc, aid, old, new, cos, n in J["ren"]:
    a = su["account.account"].browse(aid)
    assert a.name == old and sorted(a.company_ids.ids) == cos == [oc], (aid, a.name, a.company_ids.ids)
    a.name = new
    print("renamed", aid, repr(old), "->", repr(new))
made = 0
for c in J["create"]:
    if c["type"] == "asset_cash" or (c["company"], c["code"]) in SKIP_CODES:
        continue
    A = su["account.account"].with_company(c["company"])
    if A.search_count([("company_ids", "in", c["company"]), ("name", "=", c["name"])]):
        print("exists", c["company"], c["name"]); continue
    code = c["code"]
    while A.search_count([("company_ids", "in", c["company"]), ("code", "=", code)]):
        code = str(int(code) + 1)          # PGRE's code taken in this Odoo company: next free one (matching is by name)
    A.create({"name": c["name"], "code": code, "account_type": c["type"], "reconcile": c["reconcile"],
              "company_ids": [(6, 0, [c["company"]])]})
    made += 1
    print("created", c["company"], code, c["name"], "(PGRE code %s)" % c["code"] if code != c["code"] else "")
print("created total", made)
if os.environ.get("COMMIT") == "1":
    su.cr.commit(); print("COMMITTED")
else:
    su.cr.rollback(); print("ROLLED BACK")
