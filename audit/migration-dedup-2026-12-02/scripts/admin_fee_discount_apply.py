"""PRY admin fee at the standard price with the reduction as a discount line (owner, 3 Dec 2026).
Each invoice in PLAN becomes: Admin Fee 5,000 + 5% VAT, plus 'Admin Fee discount (x%)' on the Admin Fee Discount
account, so the total equals the agreed amount (`target`: PGRE's amount where PGRE bills less, else the current total).
Payments are re-matched; the contract fee line follows the invoice total. Runs in `odoo shell`; rolls back unless COMMIT=1.
PLAN: [{move, name, total, target, ...}] from the read-only planner (scratchpad admin_discount_plan.json).
"""
import json
import os
from collections import Counter

su = env(su=True, context={"allowed_company_ids": [1], "tracking_disable": True})  # noqa: F821
PL = json.load(open(os.environ.get("PLAN", "/mnt/w/admin_discount_plan.json")))
Move, Acc = su["account.move"], su["account.account"]
co = su["res.company"].browse(1)
STD, VAT = 5000.0, su["account.tax"].browse(104)  # 5% DU, the tax on the PRY admin fee
FEE_ACC = Acc.browse(1028)  # 500017 Admin Fee
assert FEE_ACC.name == "Admin Fee" and VAT.amount == 5.0
report, out = Counter(), []

disc = Acc.with_company(co).search([("name", "=", "Admin Fee Discount"), ("company_ids", "in", co.ids)], limit=1)
if not disc:
    code = next(str(c) for c in range(500030, 500100) if not Acc.with_company(co).search_count([("code", "=", str(c))]))
    disc = Acc.with_context(allowed_company_ids=co.ids).with_company(co).create(
        {"name": "Admin Fee Discount", "code": code, "account_type": "income_other", "company_ids": [(6, 0, co.ids)]})
    report["account created %s" % code] += 1

for r in PL:
    m = Move.browse(r["move"]).exists()
    T = round(r["target"], 2)
    if not m or m.state != "posted" or round(m.amount_total, 2) != round(r["total"], 2):
        out.append(("skipped, changed since plan", r["name"])); continue
    name, paid_before = m.name, m.payment_state
    rec = m.line_ids.filtered(lambda l: l.account_id.account_type == "asset_receivable")
    other = (rec.matched_debit_ids.debit_move_id | rec.matched_credit_ids.credit_move_id) - rec
    fee_line = m.invoice_line_ids.filtered(lambda l: l.account_id == FEE_ACC)
    assert len(fee_line) == 1 and len(m.invoice_line_ids) == 1, (name, "unexpected lines")
    base = round(T / 1.05, 2)
    d = round(STD - base, 2)
    m.button_draft()
    m.write({"invoice_line_ids": [
        (1, fee_line.id, {"price_unit": STD, "quantity": 1, "discount": 0, "tax_ids": [(6, 0, VAT.ids)]}),
        (0, 0, {"name": "Admin Fee discount (%.2f%% of the standard 5,250)" % (d / STD * 100), "account_id": disc.id,
                "price_unit": -d, "quantity": 1, "tax_ids": [(6, 0, VAT.ids)]})]})
    m.action_post()
    assert m.name == name, (name, m.name)
    assert round(m.amount_total, 2) == T, (name, m.amount_total, T)
    if other:
        (m.line_ids.filtered(lambda l: l.account_id.account_type == "asset_receivable") | other) \
            .filtered(lambda l: not l.reconciled).reconcile()
    if T == round(r["total"], 2):
        assert m.payment_state == paid_before, (name, paid_before, m.payment_state)
    su.cr.execute("update sale_contract_fee set amount=%s where invoice_id=%s and amount<>%s", (T, m.id, T))
    report["fee lines set to total"] += su.cr.rowcount
    report["invoices %s -> %s" % (r["total"], T)] += 1
    out.append((name, r["total"], T, d, paid_before, m.payment_state, round(m.amount_residual, 2)))

su.flush_all()
print(dict(report), "| discount account:", disc.code, disc.name)
for o in out:
    print("   ", o)
if os.environ.get("COMMIT") == "1":
    su.cr.commit(); print("COMMITTED")
else:
    su.cr.rollback(); print("ROLLED BACK")
