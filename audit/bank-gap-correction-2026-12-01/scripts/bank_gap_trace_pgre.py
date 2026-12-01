"""Read-only trace behind bank_gap_check_pgre.py.

138 PRY UBL escrow: every Odoo line on the escrow account on the dates of the extra lines (are they pairs?), and where
PGRE booked the -16,960.80 retention transfer. 299 PH UBL: for each PGRE line Odoo lacks, is the PGRE entry bound to
an Odoo record, and where did that record land (journal, account, company, state)? Writes nothing.
"""
from collections import Counter, defaultdict

from odoo.addons.sgc_pgre_sync.services.pgre_remote import PgreRemote

su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids})  # noqa: F821
remote = PgreRemote.from_env(su)
remote.authenticate()
Binding = su["pgre.sync.binding"]

print("== 138: Odoo lines on the extra-line dates")
j = su["account.journal"].browse(138)
su.cr.execute("""select l.date, l.balance, m.name, m.ref, coalesce(l.name,''), m.create_date::date, m.id, m.journal_id,
                        (select string_agg(b.model||':'||b.pgre_id, ',') from pgre_sync_binding b where b.vps_id in (m.id, coalesce(m.origin_payment_id,0))
                           and b.model in ('account.move','account.payment')) as bound
                 from account_move_line l join account_move m on m.id=l.move_id
                 where l.account_id=%s and m.state='posted' and l.date in ('2026-02-13','2026-03-31','2026-05-05','2026-05-22') order by 1,2""",
              [j.default_account_id.id])
for r in su.cr.fetchall():
    print("  ", r)
for amt in (16960.80, -16960.80):
    rows = list(remote.search_read("account.move.line", [("balance", "=", amt), ("parent_state", "=", "posted")],
                                   ["date", "move_id", "account_id", "company_id", "name"]))
    print("  PGRE lines of", amt, ":", [(r["date"], r["move_id"][1], r["account_id"][1], r["company_id"][1]) for r in rows])

print("== 299: PGRE PH UBL lines Odoo lacks")
twin_acc = [p for p in remote.search_read("account.journal", [("id", "=", 78)], ["default_account_id"])][0]["default_account_id"][0]
lines = list(remote.search_read("account.move.line", [("account_id", "=", twin_acc), ("parent_state", "=", "posted"), ("date", "<=", "2026-10-31")],
                                ["date", "balance", "move_id", "payment_id", "name", "partner_id"]))
acc = su["account.journal"].browse(299).default_account_id
su.cr.execute("""select l.date, l.balance from account_move_line l join account_move m on m.id=l.move_id
                 where l.account_id=%s and m.state='posted' and l.date<='2026-10-31'""", [acc.id])
have = Counter((str(d), round(float(b), 2)) for d, b in su.cr.fetchall())
missing = []
for l in lines:
    k = (l["date"], round(l["balance"], 2))
    if have[k]:
        have[k] -= 1
    else:
        missing.append(l)
where = defaultdict(lambda: [0, 0.0])
examples = {}
for l in missing:
    b = Binding.get_binding("account.payment", l["payment_id"][0]) if l["payment_id"] else None
    rec = None
    if b and b.vps_id:
        rec = su["account.payment"].browse(b.vps_id).exists()
        rec = rec.move_id if rec else None
    if not rec:
        b = Binding.get_binding("account.move", l["move_id"][0])
        rec = su["account.move"].browse(b.vps_id).exists() if b and b.vps_id else None
    if rec:
        bank_lines = rec.line_ids.filtered(lambda x: x.account_id.account_type == "asset_cash")
        tag = "BOUND -> %s | %s | %s | %s" % (rec.journal_id.display_name, rec.company_id.name[:30], rec.state,
                                             ",".join(bank_lines.mapped("account_id.display_name"))[:50] or "no bank line")
    else:
        tag = "NOT IN ODOO (no binding)"
    where[tag][0] += 1
    where[tag][1] += l["balance"]
    examples.setdefault(tag, []).append("%s %.2f %s %s" % (l["date"], l["balance"], l["move_id"][1][:30], (l["name"] or "")[:30]))
for tag, (n, amt) in sorted(where.items(), key=lambda x: -abs(x[1][1])):
    print("  %4d  %15.2f  %s" % (n, amt, tag))
    for e in examples[tag][:4]:
        print("          e.g.", e)
su.cr.rollback()
