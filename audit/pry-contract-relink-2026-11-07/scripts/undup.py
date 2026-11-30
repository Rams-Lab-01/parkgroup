# Odoo shell: cancel the 6 duplicate invoices the unblock run created for OC/2026/0300 (migrated twins INV/2026/01411-01417 hold
# the same installments). Same treatment as the 23 Oct sync duplicates: cancel + remove binding. Commits only with UNDUP_COMMIT=1.
import os
COMMIT = os.environ.get("UNDUP_COMMIT") == "1"
DUP = {81409: 51069, 81410: 51070, 81411: 51071, 81412: 51072, 81413: 51073, 81414: 51075}
Move = env["account.move"]
for dup_id, twin_id in DUP.items():
    d, t = Move.browse(dup_id), Move.browse(twin_id)
    assert d.state == "posted" and d.payment_state == "not_paid" and not (d.line_ids.matched_debit_ids | d.line_ids.matched_credit_ids), d.name
    assert t.state == "posted" and t.partner_id == d.partner_id and abs(t.amount_total - d.amount_total) < 0.01, (d.name, t.name)
    inst = env["sale.contract.installment"].search([("invoice_id", "=", d.id)])
    if inst:
        inst.invoice_id = t.id if not env["sale.contract.installment"].search_count([("invoice_id", "=", t.id)]) else False
    d.button_cancel()
    d.message_post(body="Cancelled: duplicate of %s (same PGRE installment, migrated copy). PGRE sync replay 2026-11-07." % t.name)
    b = env["pgre.sync.binding"].search([("model", "=", "account.move"), ("vps_id", "=", d.id)])
    print(d.name, "->", d.state, "| twin", t.name, t.payment_state, "| installment relinked" if inst else "", "| binding removed", b.pgre_id)
    b.unlink()
if COMMIT:
    env.cr.commit(); print("COMMITTED")
else:
    env.cr.rollback(); print("ROLLED BACK")
