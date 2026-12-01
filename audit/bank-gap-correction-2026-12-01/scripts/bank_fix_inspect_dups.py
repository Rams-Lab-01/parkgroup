"""Read-only: the moves behind the DUP lines of /tmp/bank_trace_<j>.csv - every line, reconciliation, payment."""
import csv
import glob

su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids})  # noqa: F821
dup_ids = {}
for path in glob.glob("/tmp/bank_trace_*.csv"):
    for r in csv.DictReader(open(path)):
        if r["class"] == "DUP":
            dup_ids.setdefault(int(r["odoo_move_id"]), []).append(path[-7:-4])
su.cr.execute("select model, vps_id from pgre_sync_binding where vps_id = any(%s) and model in ('account.move','account.payment')", [list(dup_ids)])
print("bound:", su.cr.fetchall())
for m in su["account.move"].browse(sorted(dup_ids)):
    pay = m.origin_payment_id
    print("MOVE %s %s %s %s co=%s state=%s pay=%s(%s) jrnl=%s from %s" % (m.id, m.name, m.date, m.ref and m.ref[:50], m.company_id.id, m.state,
          pay.id or "-", pay.state or "", m.journal_id.code, dup_ids[m.id]))
    for l in m.line_ids:
        rec = (l.matched_debit_ids.debit_move_id | l.matched_credit_ids.credit_move_id) - l
        print("    %-8s %-28s %14.2f %-25s rec=%s %s" % (l.account_id.with_company(m.company_id).code, l.account_id.name[:28], l.balance,
              (l.partner_id.name or "")[:25], l.reconciled, ",".join("%s" % x.move_id.name for x in rec)[:80]))
su.cr.rollback()
