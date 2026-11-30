"""Cancel the 3 company-1 installment invoices held on 30 Nov because PGRE's copy bills the payer, not the buyer.

Owner decision 17 Oct: the billed partner stays the payer on these contracts, so PGRE's copy (owner company) is kept
and the installment line is hung on it. Guards as in wrong_company_fix.py. Rolls back unless COMMIT=1.
"""
import os

COMMIT = os.environ.get("COMMIT") == "1"
su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids,  # noqa: F821
                           "tracking_disable": True, "mail_notrack": True})
Move, Line = su["account.move"], su["sale.contract.installment"]
PAIRS = [("INV/2026/00844", 1, "INV/2026/01547"), ("INV/2026/00881", 1, "INV/2026/01599"), ("INV/2026/00882", 1, "INV/2026/01603")]
ok = True
for name, co, twin_name in PAIRS:
    inv = Move.search([("name", "=", name), ("company_id", "=", co), ("move_type", "=", "out_invoice")])
    line = Line.search([("invoice_id", "=", inv.id)])
    owner = line.contract_id.company_id
    twin = Move.search([("name", "=", twin_name), ("company_id", "=", owner.id), ("move_type", "=", "out_invoice"), ("state", "=", "posted")])
    why = (len(inv) != 1 and "invoice not found") or (inv.state not in ("posted", "cancel") and inv.state) \
        or (inv.payment_state != "not_paid" and inv.payment_state) \
        or ((inv.line_ids.matched_debit_ids or inv.line_ids.matched_credit_ids) and "has matches") \
        or (len(line) != 1 and f"{len(line)} lines") or (len(twin) != 1 and "twin not found") \
        or (abs(twin.amount_total - inv.amount_total) > 0.01 and "amount differs") \
        or (Line.search_count([("invoice_id", "=", twin.id)]) and "twin already on a line")
    if why:
        print("OUT SKIP", name, why, flush=True)
        ok = False
        continue
    if inv.state == "posted":
        inv.button_draft()
        inv.button_cancel()
    line.invoice_id = twin
    if not twin.sold_id:
        twin.sold_id = line.contract_id
    print("OUT done", name, "cancelled; line", line.name, "of", line.contract_id.name, "now on", twin.name,
          twin.partner_id.name, twin.payment_state, flush=True)
su.flush_all()
if COMMIT and ok:
    env.cr.commit()  # noqa: F821
    print("OUT COMMITTED", flush=True)
else:
    env.cr.rollback()  # noqa: F821
    print("OUT ROLLED BACK", flush=True)
