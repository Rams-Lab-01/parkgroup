"""Read-only: month-by-month comparison of Odoo against PGRE, per company and account, ahead of closing months.

Companies are paired by name, accounts by name (case-insensitive; same-name accounts of one company are summed, as
the 9 Oct migration split some of them over the parent chart). For every month up to UNTIL the posted movement of
each account is compared. A month is CLEAN for a company when every bank/cash account agrees (BANK) or when every
account agrees (ALL), or when every account except receivables and revenue agrees (CORE, the owner's 1 Dec rule
for closing). The lock candidate of a company = month-end of the last CORE-clean month in an unbroken run from its first
month. Writes $OUT (csv of every differing company/month/account); prints one line per company/month.
Run in `odoo shell`; writes nothing to the database.
"""
import csv
import os
import re
from collections import defaultdict

from odoo.addons.sgc_pgre_sync.services.pgre_remote import PgreRemote

UNTIL = os.environ.get("UNTIL", "2026-10-31")
QUIET = os.environ.get("QUIET") == "1"   # 1 hides the per-month failure lines
OUT = os.environ.get("OUT", "/tmp/month_close_check.csv")
su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids})  # noqa: F821
remote = PgreRemote.from_env(su)
remote.authenticate()
key = lambda n: re.sub(r"[^a-z0-9]", "", (n or "").lower()).replace("llc", "").replace("opc", "")
akey = lambda n: re.sub(r"\s+", " ", (n or "").strip().lower())
MONTHS = {"january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7, "august": 8,
          "september": 9, "october": 10, "november": 11, "december": 12}

pcos = {key(c["name"]): c for c in remote.search_read("res.company", [], ["name"])}
pacc = {a["id"]: a for a in remote.search_read("account.account", [], ["name", "account_type"])}
rows = remote.call("account.move.line", "read_group",
                   [[("parent_state", "=", "posted"), ("date", "<=", UNTIL)], ["balance:sum"],
                    ["company_id", "account_id", "date:month"]], {"lazy": False})
pg = defaultdict(float)     # (pgre company, account name, 'YYYY-MM') -> movement
ptype = {}
for r in rows:
    if not (r.get("account_id") and r.get("company_id") and r.get("date:month")):
        continue
    mon, year = r["date:month"].split()
    ym = "%s-%02d" % (year, MONTHS[mon.lower()])
    a = pacc.get(r["account_id"][0], {"name": r["account_id"][1], "account_type": ""})
    pg[(r["company_id"][0], akey(a["name"]), ym)] += r["balance"]
    ptype[akey(a["name"])] = a["account_type"]

su.cr.execute("""select l.company_id, a.name->>'en_US', a.account_type, to_char(l.date, 'YYYY-MM'), sum(l.balance)
                 from account_move_line l join account_account a on a.id = l.account_id
                 where l.parent_state = 'posted' and l.date <= %s group by 1, 2, 3, 4""", [UNTIL])
od = defaultdict(float)
otype = {}
for c, name, atype, ym, bal in su.cr.fetchall():
    od[(c, akey(name), ym)] += float(bal)
    otype[akey(name)] = atype

cash = lambda n: "cash" in (otype.get(n) or ptype.get(n) or "")
EXCL = {"asset_receivable", "income", "income_other"}
core = lambda n: (otype.get(n) or ptype.get(n) or "") not in EXCL
w = csv.writer(open(OUT, "w", newline=""))
w.writerow(["company", "month", "account", "bank_or_cash", "core", "odoo", "pgre", "diff"])
cand = {}
print("%-40s %-7s %9s %9s %16s %16s" % ("company", "month", "bank diff", "all diff", "bank abs diff", "all abs diff"))
for co in su["res.company"].search([], order="id"):
    p = pcos.get(key(co.name))
    if not p:
        print("%-40s no PGRE company of this name" % co.name[:40])
        continue
    keys = {(n, ym) for (c, n, ym) in od if c == co.id} | {(n, ym) for (c, n, ym) in pg if c == p["id"]}
    by_month = defaultdict(lambda: [0, 0, 0.0, 0.0, 0, 0.0])
    for n, ym in keys:
        d = round(od.get((co.id, n, ym), 0.0) - pg.get((p["id"], n, ym), 0.0), 2)
        if d:
            m = by_month[ym]
            m[1] += 1
            m[3] += abs(d)
            if core(n):
                m[4] += 1
                m[5] += abs(d)
            if cash(n):
                m[0] += 1
                m[2] += abs(d)
            w.writerow([co.name, ym, n, cash(n), core(n), round(od.get((co.id, n, ym), 0.0), 2), round(pg.get((p["id"], n, ym), 0.0), 2), d])
        else:
            by_month[ym]
    run, broke = None, None
    for ym in sorted(by_month):
        b, a, bd, ad, c, cd = by_month[ym]
        if not QUIET and c:
            print("%-40s %-7s %9d %9d %16.2f %16.2f  core diff %d acc %.2f" % (co.name[:40], ym, b, a, bd, ad, c, cd))
        if c and not broke:
            broke = ym
        if not c and not broke:
            run = ym
    cand[co.id] = (co.name, run, broke, co.fiscalyear_lock_date)
print("\n%-4s %-40s %-14s %-12s %s" % ("id", "company", "lock through", "first fail", "current soft lock"))
for cid, (n, run, broke, cur) in cand.items():
    print("%-4s %-40s %-14s %-12s %s" % (cid, n[:40], run or "-", broke or "-", cur or "-"))
su.cr.rollback()
