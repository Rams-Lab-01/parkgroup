"""Owner decision 2 Dec 2026: payments post straight to the journal's bank/cash account, as PGRE books them (PGRE
journals have no outstanding account). Sets payment_account_id of every inbound/outbound payment method line of the
bank and cash journals to the journal's own account. om_account_reconcile (1.0.5) re-points such a line to Outstanding
when a bank statement line is matched to it, so statement matching keeps working.
TEST=1 also posts a throwaway customer payment in each changed journal and checks its bank line (always rolled back).
Run in `odoo shell`; rolls back unless COMMIT=1. Prints counts only.
"""
import os

su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids})  # noqa: F821
journals = su["account.journal"].search([("type", "in", ("bank", "cash")), ("default_account_id", "!=", False)])
changed = su["account.journal"]
n = 0
for j in journals:
    for ml in j.inbound_payment_method_line_ids | j.outbound_payment_method_line_ids:
        if ml.payment_account_id != j.default_account_id:
            ml.payment_account_id = j.default_account_id
            changed |= j
            n += 1
su.flush_all()
print("journals", len(journals), "| changed", len(changed), "| method lines set", n)
if os.environ.get("TEST") == "1":
    ok = bad = 0
    partner = su["res.partner"].search([], limit=1)
    for j in changed.filtered(lambda x: x.inbound_payment_method_line_ids):
        p = su["account.payment"].with_company(j.company_id).create({
            "payment_type": "inbound", "partner_type": "customer", "partner_id": partner.id, "amount": 1.0,
            "journal_id": j.id, "date": "2026-12-02"})
        p.action_post()
        accs = p.move_id.line_ids.account_id
        ok, bad = (ok + 1, bad) if j.default_account_id in accs else (ok, bad + 1)
    print("test payments posting to the journal account", ok, "| not", bad)
    su.cr.rollback()
    print("ROLLED BACK (test)")
elif os.environ.get("COMMIT") == "1":
    su.cr.commit()
    print("COMMITTED")
else:
    su.cr.rollback()
    print("ROLLED BACK")
