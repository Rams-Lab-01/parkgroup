"""Copy PGRE's reference, line labels and the 2 missing line partners onto the 178 entries moved by jv_move_apply.py.
Journal, number, date, accounts and amounts already equal PGRE. Partners Odoo already has (same contact, tidied name)
are kept. Runs in `odoo shell`; rolls back unless COMMIT=1. Input PLAN: {ref: [[move, name, ref]],
label: [[line, label]], partner: [[line, exact partner name]]}.
"""
import json
import os
from collections import Counter

su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids})  # noqa: F821
PL = json.load(open(os.environ.get("PLAN", "/mnt/w/jv178_info_plan.json")))
cr, report, skipped = su.cr, Counter(), []

for mid, name, ref in PL["ref"]:
    cr.execute("update account_move set ref=%s where id=%s and name=%s and state='posted'", (ref or None, mid, name))
    report["references set"] += cr.rowcount
    if not cr.rowcount:
        skipped.append(("ref", name))
moves = [m for m, _, _ in PL["ref"]]
for lid, label in PL["label"]:
    cr.execute("update account_move_line set name=%s where id=%s and move_id = any(%s)", (label, lid, moves))
    report["labels set"] += cr.rowcount
    if not cr.rowcount:
        skipped.append(("label", lid))
for lid, pname in PL["partner"]:
    p = su["res.partner"].search([("name", "=", pname)])
    if len(p) != 1:
        skipped.append(("partner", lid, pname, len(p))); continue
    cr.execute("update account_move_line set partner_id=%s where id=%s and partner_id is null and move_id = any(%s)", (p.id, lid, moves))
    report["partners set"] += cr.rowcount
su.invalidate_all()
print(dict(report), "| skipped:", skipped)
if os.environ.get("COMMIT") == "1":
    cr.commit(); print("COMMITTED")
else:
    cr.rollback(); print("ROLLED BACK")
