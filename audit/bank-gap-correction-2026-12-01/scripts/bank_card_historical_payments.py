"""The Accounting dashboard's bank card shows Balance = statement running balance + every payment booked straight on the
bank (outstanding_account_id = the journal's bank account), on the assumption that such payments never appear on a
statement. Payments dated before the statements start (CUTOFF) are already inside the first statement's opening
balance, so the card counted them twice (J310 by 30.27M). Their outstanding_account_id is set to what Odoo computes from
the payment method (Outstanding Receipts/Payments); the posted entry stays on the bank account, so no balance moves.
Run in `odoo shell`: rolls back unless COMMIT=1.
"""
import os

COMMIT = os.environ.get("COMMIT") == "1"
CUTOFF = os.environ.get("CUTOFF", "2026-10-31")
JOURNALS = [int(j) for j in os.environ.get("JOURNALS", "310,376,138,307,136,299,516,440,576").split(",")]
su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids,  # noqa: F821
                           "tracking_disable": True, "mail_notrack": True})
J = su["account.journal"].browse(JOURNALS)


def cards():
    direct = J._get_direct_bank_payments()
    return {j.id: j.current_statement_balance + direct[j.id][1] for j in J}


before = cards()
for j in J:
    chart = su["account.chart.template"].with_context(allowed_company_ids=j.company_id.root_id.ids)
    target = {"inbound": chart.ref("account_journal_payment_debit_account_id"),
              "outbound": chart.ref("account_journal_payment_credit_account_id")}
    pays = su["account.payment"].search([("journal_id", "=", j.id), ("move_id.state", "=", "posted"), ("date", "<=", CUTOFF),
                                         ("outstanding_account_id", "=", j.default_account_id.id)])
    states = [(p.state, p.is_matched) for p in pays]
    for p in pays:
        p.outstanding_account_id = target[p.payment_type]
    su.flush_all()
    pays.invalidate_recordset()
    changed = sum(1 for p, s in zip(pays, states) if (p.state, p.is_matched) != s)
    if changed:
        raise ValueError("J%s: %d payments changed state" % (j.id, changed))
    print("J%-4s %-32s %4d payments | card %16.2f -> %16.2f | last statement %16.2f" % (
        j.id, j.name[:32], len(pays), before[j.id], cards()[j.id], j.last_statement_id.balance_end_real))
if COMMIT:
    su.cr.commit()
    print("COMMITTED")
else:
    su.cr.rollback()
    print("DRY RUN: rolled back")
