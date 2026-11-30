"""Put Odoo-raised installment invoices that sit in the wrong company into the company that owns the project.

Input: <PGNUM_DIR>/decisions.csv, one row per company-1 invoice (built from the proof: the PGRE contract for the
unit sits in the owner company, and the PGRE / owner-company invoice for the same installment where one exists).
  DUPLICATE  the owner company already bills this installment (twin): cancel the company-1 copy, hang the
             installment line on the twin (and link the twin to the contract when it has no or a wrong link)
  MOVE       no copy in the owner company: cancel the company-1 copy, re-raise it from the installment line
             in the owner company with the same partner, dates and amount
  HOLD       left as is
Runs in `odoo shell`. Rolls back unless COMMIT=1. Writes <PGNUM_OUT>/fix_report.json.
"""
import csv
import json
import os

COMMIT = os.environ.get("COMMIT") == "1"
SRC = os.environ.get("PGNUM_DIR", "/mnt/pgnum")
OUT = os.environ.get("PGNUM_OUT", "/mnt/out")
cr = env.cr  # noqa: F821
su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids,  # noqa: F821
                           "tracking_disable": True, "mail_notrack": True, "mail_create_nolog": True})
Move, Line = su["account.move"], su["sale.contract.installment"]
rep = {"done": [], "skipped": [], "errors": []}


def recv(company_ids):
    cr.execute("""select l.company_id, round(sum(l.balance), 2) from account_move_line l join account_account a on a.id=l.account_id
                  where l.parent_state='posted' and a.account_type='asset_receivable' and l.company_id = any(%s) group by 1""",
               [company_ids])
    return dict(cr.fetchall())


before = recv([1, 65, 66])
rows = list(csv.DictReader(open(f"{SRC}/decisions.csv", encoding="utf-8")))
for row in rows:
    if row["action"] == "HOLD":
        rep["skipped"].append({"invoice": row["invoice"], "why": row["reason"]})
        continue
    inv = Move.browse(int(row["inv_id"]))
    owner = su["res.company"].browse(int(row["owner_company"]))
    line = Line.search([("invoice_id", "=", inv.id)])
    why = (inv.company_id.id != 1 and "not in company 1 any more") or (inv.state != "posted" and f"state {inv.state}") \
        or (inv.payment_state != "not_paid" and f"payment {inv.payment_state}") \
        or (inv.line_ids.matched_debit_ids or inv.line_ids.matched_credit_ids) and "has reconciliations" \
        or (len(line) != 1 and f"{len(line)} installment lines") \
        or (line.contract_id.property_id.project_id._legal_company() != owner and "owner changed")
    twin = None
    if not why and row["action"] == "DUPLICATE":
        twin = Move.search([("name", "=", row["twin"]), ("company_id", "=", owner.id), ("move_type", "=", "out_invoice"),
                            ("state", "=", "posted")])
        why = (len(twin) != 1 and f"twin {row['twin']} found {len(twin)} times") \
            or (twin.partner_id.commercial_partner_id != inv.partner_id.commercial_partner_id and "twin partner differs") \
            or (abs(twin.amount_total - inv.amount_total) > 0.01 and "twin amount differs") \
            or (Line.search_count([("invoice_id", "=", twin.id)]) and "twin already on an installment line")
    if why:
        rep["skipped"].append({"invoice": inv.name, "why": why})
        continue
    try:
        with cr.savepoint():
            old = {"name": inv.name, "partner": inv.partner_id, "date": inv.invoice_date, "due": inv.invoice_date_due,
                   "amount": inv.amount_total, "ref": inv.ref}
            inv.button_draft()
            inv.button_cancel()
            if twin:
                line.invoice_id = twin
                linked = twin.sold_id
                if not linked or linked.buyer_id.commercial_partner_id != twin.partner_id.commercial_partner_id:
                    twin.sold_id = line.contract_id          # twin had no / a wrong contract link
                new = twin
            else:
                line._generate_invoices(post=False)
                new = line.invoice_id
                assert new != inv and new.state == "draft", "no new invoice raised"
                new.write({"partner_id": old["partner"].id, "invoice_date": old["date"],
                           "invoice_date_due": old["due"], "ref": old["ref"]})
                assert abs(new.amount_total - old["amount"]) < 0.01, f"amount {new.amount_total} != {old['amount']}"
                new.action_post()
            assert new.company_id == owner and new.state == "posted", f"{new.name} in {new.company_id.name} {new.state}"
            su.flush_all()
        rep["done"].append({"action": row["action"], "cancelled": old["name"], "now": new.name, "company": owner.name,
                            "contract": line.contract_id.name, "partner": old["partner"].name, "amount": old["amount"],
                            "due": str(old["due"]), "twin_link_set": bool(twin) and twin.sold_id == line.contract_id})
    except Exception as exc:  # noqa: BLE001
        su.invalidate_all()
        rep["errors"].append({"invoice": row["invoice"], "error": str(exc).splitlines()[0][:300]})

after = recv([1, 65, 66])
moved = round(sum(d["amount"] for d in rep["done"] if d["action"] == "MOVE"), 2)
dup = round(sum(d["amount"] for d in rep["done"] if d["action"] == "DUPLICATE"), 2)
rep["receivable"] = {"before": before, "after": after, "moved": moved, "duplicates_cancelled": dup}
# company 1 loses everything handled; the owners gain exactly the re-raised amount
d1 = round(after.get(1, 0) - before.get(1, 0), 2)
downer = round(sum(after.get(c, 0) - before.get(c, 0) for c in (65, 66)), 2)
rep["checks"] = {"company1_drop_ok": abs(d1 + moved + dup) < 0.05, "owner_gain_ok": abs(downer - moved) < 0.05,
                 "company1_delta": d1, "owner_delta": downer}
print("OUT done", len(rep["done"]), "skipped", len(rep["skipped"]), "errors", len(rep["errors"]), flush=True)
print("OUT moved", moved, "duplicates cancelled", dup, "checks", rep["checks"], flush=True)
for e in rep["errors"][:10]:
    print("OUT ERR", e, flush=True)
os.makedirs(OUT, exist_ok=True)
json.dump(rep, open(f"{OUT}/fix_report.json", "w"), indent=1, default=str)
if COMMIT:
    cr.commit()
    print("OUT COMMITTED", flush=True)
else:
    cr.rollback()
    print("OUT ROLLED BACK", flush=True)
