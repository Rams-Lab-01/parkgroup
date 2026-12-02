"""Read-only: re-check the open rows of the PGRE FUNDS sheet's ITEMS tab against PGRE as of today.

For each open "In PG Funds, not in PGRE" row: does PGRE now hold a posted line on that account with the same amount
within +/-7 days, and if not, where (which account) does PGRE hold that amount in November? For the escrow-retention
rows: what has PGRE posted on the retention account in November so far. Prints counts and account names only.
Run in `odoo shell`; writes nothing.
"""
import datetime as dt
from collections import defaultdict

from odoo.addons.sgc_pgre_sync.services.pgre_remote import PgreRemote

su = env(su=True)  # noqa: F821
r = PgreRemote.from_env(su)
r.authenticate()
D = lambda s: dt.datetime.strptime(s, "%d-%b-%Y").date()

# (PGRE account id, date, amount on that account, sheet row) - open rows of ITEMS as read on 1 Dec 2026
OPEN = [
    (4260, "04-Nov-2026", -1.01, "PBR2-Escrow row 1997"), (4260, "04-Nov-2026", -20.08, "PBR2-Escrow row 1999"),
    (717, "01-Nov-2026", -40000.00, "Cash row 1101"), (717, "05-Nov-2026", -787.50, "Cash row 1947"),
    (717, "06-Nov-2026", 43600.00, "Cash row 1948"), (717, "06-Nov-2026", 43400.00, "Cash row 1949"),
    (717, "07-Nov-2026", -40000.00, "Cash row 1953"), (717, "07-Nov-2026", -40000.00, "Cash row 1952"),
    (717, "09-Nov-2026", -40000.00, "Cash row 1956"), (717, "11-Nov-2026", 11000.00, "Cash row 1959"),
    (717, "13-Nov-2026", -483.00, "Cash row 1962"), (717, "20-Nov-2026", 10000.00, "Cash row 1971"),
    (717, "21-Nov-2026", -40000.00, "Cash row 1975"), (717, "21-Nov-2026", -40000.00, "Cash row 1976"),
    (717, "22-Nov-2026", -40000.00, "Cash row 1978"), (717, "22-Nov-2026", -40000.00, "Cash row 1979"),
    (717, "23-Nov-2026", -40000.00, "Cash row 1981"),
]
RETENTION = {4651: 17764.72 + 3351.69, 4261: 3344.55 + 784.05 + 1171.25 + 548.70 + 549.59 + 536.78 + 524.25 + 547.50
             + 533.15 + 1095.10 + 532.65 + 544.85 + 797.05 + 548.35 + 560.11 + 1400.00 + 534.35 * 3 + 3300.60
             + 3595.35 + 1114.60 + 10096.62}

acc = {a["id"]: "%s %s" % (a.get("code") or "", a["name"]) for a in r.search_read("account.account", [], ["name", "code"])}
nov = list(r.search_read("account.move.line", [("parent_state", "=", "posted"), ("date", ">=", "2026-10-25"),
                                                ("date", "<=", "2026-12-01")],
                         ["account_id", "date", "balance", "move_id", "company_id"]))
by_amt = defaultdict(list)
for l in nov:
    by_amt[round(l["balance"], 2)].append(l)

used = set()
print("== open 'In PG Funds, not in PGRE' rows ==")
for aid, d, amt, row in OPEN:
    hits = [l for l in by_amt[round(amt, 2)] if l["id"] not in used and abs((dt.date.fromisoformat(str(l["date"])) - D(d)).days) <= 7]
    same = [l for l in hits if l["account_id"][0] == aid]
    if same:
        used.add(same[0]["id"])
        print("%-22s %12.2f NOW IN PGRE  %s %s" % (row, amt, same[0]["move_id"][1], same[0]["date"]))
    else:
        where = sorted({"%s [%s]" % (acc.get(l["account_id"][0], l["account_id"][1]), l["company_id"][1]) for l in hits})
        print("%-22s %12.2f not on %s; same amount +/-7d on: %s" % (row, amt, aid, "; ".join(where[:4]) or "nowhere"))

print("\n== retention accounts, November ==")
for aid, expect in RETENTION.items():
    ls = [l for l in nov if l["account_id"][0] == aid and str(l["date"]) >= "2026-11-01"]
    print("%s: sheet open %.2f | PGRE Nov lines %d sum %.2f | %s" % (
        acc.get(aid), expect, len(ls), sum(l["balance"] for l in ls),
        ", ".join(sorted({"%s %s %.2f" % (l["move_id"][1], l["date"], l["balance"]) for l in ls}))[:400]))
