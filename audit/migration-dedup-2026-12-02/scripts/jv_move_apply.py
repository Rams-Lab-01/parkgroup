"""Move Odoo entries still in Journal Voucher into the voucher journal PGRE holds them in (PGRE's 19-Nov JV move),
under PGRE's number. Content is already identical (checked by jv_check.py), so only journal + number change.
Runs in `odoo shell`; rolls back unless COMMIT=1. Input ROWS: [[odoo id, odoo name, pgre id, pgre name, pgre journal, co]].
"""
import json
import os
from collections import Counter

su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids})  # noqa: F821
Move, Jr = su["account.move"], su["account.journal"]
rows = json.load(open(os.environ.get("ROWS", "/mnt/w/jv_to_voucher.json")))
report, skipped, created = Counter(), [], []

# PGI has no Inter Bank/cash journal in Odoo; PGRE has it (code IntBK). General type: no accounts get created.
for co in {r[5] for r in rows if r[3].startswith("IntBK/")}:
    if not Jr.search([("company_id", "=", co), ("code", "=", "IntBK")]):
        Jr.create({"name": "Inter Bank/cash", "code": "IntBK", "type": "general", "company_id": co})
        created.append(co)

for oid, oname, pid, pname, pjname, co in rows:
    m = Move.browse(oid).exists()
    j = Jr.search([("company_id", "=", co), ("code", "=", pname.split("/")[0])])
    if not m or m.name != oname or m.state != "posted" or m.journal_id.code != "JV" or len(j) != 1:
        skipped.append((oname, "changed since export or no journal")); continue
    if Move.search_count([("journal_id", "=", j.id), ("name", "=", pname), ("id", "!=", m.id)]):
        skipped.append((oname, pname + " already used")); continue
    su.cr.execute("update account_move set journal_id=%s, name=%s where id=%s", (j.id, pname, m.id))
    su.cr.execute("update account_move_line set journal_id=%s where move_id=%s", (j.id, m.id))
    su.invalidate_all()
    m._compute_split_sequence()
    report["moved to %s" % j.code] += 1

su.flush_all()
ids = [r[0] for r in rows]
left = Move.search_count([("id", "in", ids), ("journal_id.code", "=", "JV")])
bad = Move.search([("id", "in", ids)]).filtered(lambda m: m.line_ids.journal_id != m.journal_id or abs(sum(m.line_ids.mapped("balance"))) > 0.005)
assert not bad, ("line journal/balance mismatch", bad.mapped("name"))
print(dict(report), "| journals created in co:", created, "| still in JV:", left)
for s in skipped:
    print("   skipped", s)
if os.environ.get("COMMIT") == "1":
    su.cr.commit(); print("COMMITTED")
else:
    su.cr.rollback(); print("ROLLED BACK")
