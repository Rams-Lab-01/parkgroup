"""Read-only: every line on the bank account of the statement journals, Odoo against PGRE, up to CUT.

Lines are paired through the sync bindings first (Odoo move/payment <-> PGRE move/payment), then the unbound Odoo
lines (migration copies) by date + amount against the PGRE lines still unpaired. What is left is classified:

  DUP        unbound Odoo line, same date + amount as a PGRE line already paired with a bound Odoo line
  ODOO_ONLY  Odoo line with no PGRE counterpart (bound to a PGRE entry no longer on this account, or unbound)
  MISSING    PGRE line with no binding at all: never copied
  ELSEWHERE  PGRE line whose entry is bound, but the Odoo copy is not on this bank account / company
Statement-line entries (the imported bank statements) are left out: they are the bank's side, not the books.
Writes $OUT<journal>.csv (default /tmp/bank_trace_). Run in `odoo shell`; writes nothing to the database.
"""
import csv
import os
import re
from collections import defaultdict

from odoo.addons.sgc_pgre_sync.services.pgre_remote import PgreRemote

CUT = os.environ.get("CUT", "2026-11-30")
OUT = os.environ.get("OUT", "/tmp/bank_trace_")
JOURNALS = [int(j) for j in os.environ.get("JOURNALS", "310,376,138,307,136,299,516,440,576").split(",")]
# Journals whose PGRE twin is not found by name + company: "<odoo journal>:<PGRE bank account id>,..."
TWIN = {int(a): int(b) for a, b in (x.split(":") for x in os.environ.get("TWIN", "576:4651").split(",") if x)}
su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids})  # noqa: F821
remote = PgreRemote.from_env(su)
remote.authenticate()
key = lambda n: re.sub(r"[^a-z0-9]", "", (n or "").lower()).replace("llc", "").replace("opc", "")
pj = list(remote.search_read("account.journal", [("type", "=", "bank")], ["name", "company_id", "default_account_id"]))

su.cr.execute("select model, vps_id, pgre_id from pgre_sync_binding where model in ('account.move','account.payment') and vps_id is not null")
to_pgre = {(m, v): p for m, v, p in su.cr.fetchall()}
from_pgre = {(m, p): v for (m, v), p in to_pgre.items()}

for jid in JOURNALS:
    j = su["account.journal"].browse(jid)
    acc = j.default_account_id
    twins = [p for p in pj if p["name"].strip().lower() == j.name.strip().lower() and key(p["company_id"][1]) == key(j.company_id.name)]
    if jid in TWIN:
        twins = [{"id": "acct %s" % TWIN[jid], "default_account_id": [TWIN[jid]]}]
    print("=" * 110)
    if len(twins) != 1:
        cands = [p for p in pj if key(p["name"])[:10] == key(j.name)[:10]]
        print("J%s %s / %s: no single PGRE twin. Same-name PGRE journals:" % (jid, j.name, j.company_id.name))
        for p in cands:
            bal = sum(l["balance"] for l in remote.search_read("account.move.line", [
                ("account_id", "=", p["default_account_id"][0]), ("parent_state", "=", "posted"), ("date", "<=", "2026-10-31")], ["balance"]))
            print("     PGRE J%s %-34s %-40s acct %-40s bal 31 Oct %.2f" % (p["id"], p["name"], p["company_id"][1][:40], p["default_account_id"][1][:40], bal))
        continue
    twin = twins[0]
    plines = list(remote.search_read("account.move.line", [("account_id", "=", twin["default_account_id"][0]),
                                                           ("parent_state", "=", "posted"), ("date", "<=", CUT)],
                                     ["date", "balance", "move_id", "payment_id", "name", "partner_id"]))
    su.cr.execute("""select l.id, l.date, l.balance, m.id, m.origin_payment_id, m.name, coalesce(l.name,''), coalesce(p.name,''), m.create_date::date
                     from account_move_line l join account_move m on m.id=l.move_id left join res_partner p on p.id=l.partner_id
                     where l.account_id=%s and l.company_id=%s and m.state='posted' and l.date<=%s and m.statement_line_id is null
                     order by l.date, l.id""", [acc.id, j.company_id.id, CUT])
    olines = su.cr.fetchall()

    # PGRE lines by PGRE key -> list of open (unpaired) lines
    pg_by_key = defaultdict(list)
    for l in plines:
        l["_paired"] = False
        pg_by_key[("account.payment", l["payment_id"][0]) if l["payment_id"] else ("account.move", l["move_id"][0])].append(l)
        if l["payment_id"]:   # a payment's entry may be bound as a move too
            pg_by_key[("account.move", l["move_id"][0])].append(l)

    def take(cands, amount, date=None):
        for l in cands:
            if not l["_paired"] and round(l["balance"] - amount, 2) == 0 and (date is None or l["date"] == date):
                l["_paired"] = True
                return l
        return None

    paired, unbound, odoo_only = [], [], []
    for o in olines:
        lid, d, bal, mid, pay, mname, label, partner, created = o
        keys = []
        if pay and ("account.payment", pay) in to_pgre:
            keys.append(("account.payment", to_pgre[("account.payment", pay)]))
        if ("account.move", mid) in to_pgre:
            keys.append(("account.move", to_pgre[("account.move", mid)]))
        if not keys:
            unbound.append(o)
            continue
        hit = None
        for k in keys:
            hit = take(pg_by_key.get(k, []), float(bal))
            if hit:
                break
        (paired if hit else odoo_only).append((o, "bound to PGRE %s:%s, not on this PGRE account (or amount differs)" % keys[0]))
    dups = []
    for o in unbound:
        hit = take(plines, float(o[2]), str(o[1]))
        if hit:
            paired.append((o, "unbound, paired by date+amount"))
        elif any(l["_paired"] and l["date"] == str(o[1]) and round(l["balance"] - float(o[2]), 2) == 0 for l in plines):
            dups.append((o, "unbound copy of a PGRE line already in Odoo"))
        else:
            odoo_only.append((o, "unbound, no PGRE line with this date + amount"))
    missing, elsewhere = [], []
    for l in plines:
        if l["_paired"]:
            continue
        vid = None
        if l["payment_id"]:
            vid = from_pgre.get(("account.payment", l["payment_id"][0]))
            rec = su["account.payment"].browse(vid).exists().move_id if vid else None
        if not vid:
            vid = from_pgre.get(("account.move", l["move_id"][0]))
            rec = su["account.move"].browse(vid).exists() if vid else None
        if not vid:
            missing.append((l, "no binding"))
        else:
            where = "deleted in Odoo" if not rec else "%s | %s | %s | %s" % (
                rec.name, rec.company_id.name[:25], rec.state,
                ",".join(sorted({"%s" % x.account_id.with_company(rec.company_id).code for x in rec.line_ids if x.account_id.account_type == "asset_cash"})) or "no bank line")
            elsewhere.append((l, where))

    o_tot = sum(float(o[2]) for o in olines)
    p_tot = sum(l["balance"] for l in plines)
    s = lambda rows, i=2: sum(float(r[0][i]) if isinstance(r[0], tuple) else r[0]["balance"] for r in rows)
    print("J%s %s / %s  PGRE #%s  cut %s" % (jid, j.name, j.company_id.name, twin["id"], CUT))
    print("   Odoo %d lines %.2f | PGRE %d lines %.2f | Odoo-PGRE %.2f" % (len(olines), o_tot, len(plines), p_tot, o_tot - p_tot))
    print("   paired %d | DUP %d (%.2f) | ODOO_ONLY %d (%.2f) | MISSING %d (%.2f) | ELSEWHERE %d (%.2f) | explains %.2f" % (
        len(paired), len(dups), s(dups), len(odoo_only), s(odoo_only), len(missing), s(missing), len(elsewhere), s(elsewhere),
        s(dups) + s(odoo_only) - s(missing) - s(elsewhere)))
    with open("%s%s.csv" % (OUT, jid), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["class", "side", "date", "amount", "entry", "label", "partner", "odoo_move_id", "pgre_move", "detail", "pgre_key"])
        for cls, rows in (("DUP", dups), ("ODOO_ONLY", odoo_only)):
            for o, why in rows:
                w.writerow([cls, "odoo", o[1], o[2], o[5], o[6][:80], o[7][:40], o[3], "", why + " | created %s" % o[8], ""])
        for cls, rows in (("MISSING", missing), ("ELSEWHERE", elsewhere)):
            for l, why in rows:
                w.writerow([cls, "pgre", l["date"], l["balance"], "", (l["name"] or "")[:80], l["partner_id"] and l["partner_id"][1][:40],
                            "", l["move_id"][1][:60], why,
                            "account.payment:%s" % l["payment_id"][0] if l["payment_id"] else "account.move:%s" % l["move_id"][0]])
su.cr.rollback()
