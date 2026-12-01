"""Read-only check: bank statement opening (1 Nov) vs Odoo book vs PGRE book for the UBL escrow (138) and PH UBL (299).

For each journal: book balance at 31 Oct in Odoo and in its PGRE twin, PGRE month-by-month balances, PGRE's own
bank statements on that journal (last ending balances), and the largest PGRE entries. Run in `odoo shell`; writes nothing.
"""
import os
import re
from collections import defaultdict

from odoo.addons.sgc_pgre_sync.services.pgre_remote import PgreRemote

CUT = os.environ.get("CUT", "2026-10-31")
JOURNALS = {138: (6338885.89, 6370740.07), 299: (1187.00, 33267.40)}  # bank opening 1 Nov, closing 30 Nov
su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids})  # noqa: F821


def key(name):
    return re.sub(r"[^a-z0-9]", "", (name or "").lower()).replace("llc", "").replace("opc", "")


remote = PgreRemote.from_env(su)
remote.authenticate()
pj = list(remote.search_read("account.journal", [("type", "=", "bank")], ["name", "code", "company_id", "default_account_id"]))
for jid, (bank_open, bank_close) in JOURNALS.items():
    j = su["account.journal"].browse(jid)
    acc = j.default_account_id
    su.cr.execute("""select coalesce(sum(l.balance),0), count(*), min(l.date) from account_move_line l join account_move m on m.id=l.move_id
                     where l.account_id=%s and l.company_id=%s and m.state='posted' and l.date<=%s""", [acc.id, j.company_id.id, CUT])
    o_bal, o_n, o_first = su.cr.fetchone()
    twin = [p for p in pj if p["name"].strip().lower() == j.name.strip().lower() and key(p["company_id"][1]) == key(j.company_id.name)][0]
    lines = list(remote.search_read("account.move.line", [("account_id", "=", twin["default_account_id"][0]), ("parent_state", "=", "posted"),
                                                          ("date", "<=", CUT)], ["date", "balance", "move_id", "name", "partner_id", "payment_id"]))
    p_bal = sum(l["balance"] for l in lines)
    print("=" * 100)
    print("JOURNAL %s %s / %s  acct %s %s" % (jid, j.name, j.company_id.name, acc.code, acc.name))
    print("  bank opening 1 Nov %.2f | Odoo book 31 Oct %.2f (%d lines from %s) | PGRE #%s %s book 31 Oct %.2f (%d lines)" % (
        bank_open, o_bal, o_n, o_first, twin["id"], twin["default_account_id"][1], p_bal, len(lines)))
    print("  Odoo - bank %.2f | PGRE - bank %.2f | Odoo - PGRE %.2f" % (o_bal - bank_open, p_bal - bank_open, o_bal - p_bal))
    month, run = defaultdict(float), 0.0
    for l in lines:
        month[l["date"][:7]] += l["balance"]
    print("  PGRE month: net / running")
    for m in sorted(month):
        run += month[m]
        print("    %s %15.2f %16.2f" % (m, month[m], run))
    st = list(remote.search_read("account.bank.statement", [("journal_id", "=", twin["id"])],
                                 ["name", "date", "balance_start", "balance_end_real"], order="date desc"))[:6]
    print("  PGRE statements on this journal:", len(st))
    for s in st:
        print("    ", s["date"], s["name"], s["balance_start"], "->", s["balance_end_real"])
    sl = list(remote.search_read("account.bank.statement.line", [("journal_id", "=", twin["id"])], ["date", "amount", "is_reconciled"],
                                 order="date desc"))
    print("  PGRE statement lines: %d (reconciled %d), sum %.2f, last %s" % (
        len(sl), sum(1 for s in sl if s["is_reconciled"]), sum(s["amount"] for s in sl), sl[0]["date"] if sl else None))
    su.cr.execute("""select l.date, l.balance, m.name, coalesce(l.name,''), coalesce(p.name,''), m.create_date::date, m.id
                     from account_move_line l join account_move m on m.id=l.move_id left join res_partner p on p.id=l.partner_id
                     where l.account_id=%s and l.company_id=%s and m.state='posted' and l.date<=%s order by l.date""", [acc.id, j.company_id.id, CUT])
    pg = defaultdict(int)
    for l in lines:
        pg[(l["date"], round(l["balance"], 2))] += 1
    extra = []
    for r in su.cr.fetchall():
        k = (str(r[0]), round(float(r[1]), 2))
        if pg[k]:
            pg[k] -= 1
        else:
            extra.append(r)
    print("  Odoo lines with no same date+amount line in PGRE: %d, sum %.2f" % (len(extra), sum(float(r[1]) for r in extra)))
    for r in extra:
        print("    %s %15.2f  %-24s %-40s %-28s created %s move %s" % (r[0], r[1], r[2][:24], r[3][:40], r[4][:28], r[5], r[6]))
    missing = [(k, n) for k, n in pg.items() if n]
    print("  PGRE lines with no Odoo twin: %d, sum %.2f" % (sum(n for _, n in missing), sum(k[1] * n for k, n in missing)))
    for k, n in sorted(missing):
        print("    %s %15.2f x%d" % (k[0], k[1], n))
    print("  PGRE 12 largest lines (date, balance, entry, label, partner):")
    for l in sorted(lines, key=lambda l: -abs(l["balance"]))[:12]:
        print("    %s %15.2f  %-28s %-40s %s" % (l["date"], l["balance"], l["move_id"][1][:28], (l["name"] or "")[:40],
                                                l["partner_id"][1][:30] if l["partner_id"] else ""))
su.cr.rollback()
