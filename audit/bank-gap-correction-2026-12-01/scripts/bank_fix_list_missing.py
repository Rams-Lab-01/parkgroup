"""Read-only: the PGRE entries on the statement journals' bank accounts (up to CUT) that Odoo never copied.
Prints each one with its counterpart lines, so customer/vendor balances it would touch are visible."""
import os
import re
from collections import Counter

from odoo.addons.sgc_pgre_sync.services.pgre_remote import PgreRemote

CUT = os.environ.get("CUT", "2026-11-30")
JOURNALS = [int(j) for j in os.environ.get("JOURNALS", "310,376,307,136,299,516").split(",")]
su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids})  # noqa: F821
Binding, Param = su["pgre.sync.binding"], su["ir.config_parameter"]
key = lambda n: re.sub(r"[^a-z0-9]", "", (n or "").lower()).replace("llc", "").replace("opc", "")
remote = PgreRemote.from_env(su)
remote.authenticate()
held = {m: {int(i) for i in (Param.get_param(f"pgre_sync.hold.{m}") or "").replace(" ", "").split(",") if i.isdigit()}
        for m in ("account.move", "account.payment")}
pj = list(remote.search_read("account.journal", [("type", "=", "bank")], ["name", "company_id", "default_account_id"]))
for jid in JOURNALS:
    j = su["account.journal"].browse(jid)
    twin = [p for p in pj if p["name"].strip().lower() == j.name.strip().lower() and key(p["company_id"][1]) == key(j.company_id.name)][0]
    lines = list(remote.search_read("account.move.line", [("account_id", "=", twin["default_account_id"][0]),
                 ("parent_state", "=", "posted"), ("date", "<=", CUT)], ["move_id", "payment_id"]))
    pays = sorted({l["payment_id"][0] for l in lines if l["payment_id"]})
    moves = sorted({l["move_id"][0] for l in lines if not l["payment_id"]})
    new_pay = [i for i in pays if not Binding.get_binding("account.payment", i)]
    new_move = [i for i in moves if not Binding.get_binding("account.move", i)]
    print("=" * 100)
    print("J%s %s / %s: new payments %d (held %d), new entries %d (held %d)" % (jid, j.name, j.company_id.name, len(new_pay),
          len(set(new_pay) & held["account.payment"]), len(new_move), len(set(new_move) & held["account.move"])))
    types = Counter()
    for p in remote.read("account.payment", new_pay, ["name", "date", "amount", "payment_type", "partner_type", "partner_id", "move_id"]) if new_pay else []:
        print("  PAY %s %s %s %s %.2f %s%s" % (p["id"], p["name"], p["date"], p["payment_type"], p["amount"], p["partner_type"],
              " HELD" if p["id"] in held["account.payment"] else ""))
    for m in remote.read("account.move", new_move, ["name", "date", "ref", "journal_id", "line_ids"]) if new_move else []:
        ml = remote.read("account.move.line", m["line_ids"], ["account_id", "partner_id", "balance", "reconciled", "account_type"])
        other = [l for l in ml if l["account_id"][0] != twin["default_account_id"][0]]
        for l in other:
            types[l["account_type"]] += 1
        print("  MOVE %s %s %s %s [%s]%s" % (m["id"], m["name"], m["date"], (m["ref"] or "")[:45], m["journal_id"][1][:20], " HELD" if m["id"] in held["account.move"] else ""))
        for l in other:
            print("        %-45s %14.2f %-25s %s%s" % (l["account_id"][1][:45], l["balance"], (l["partner_id"] and l["partner_id"][1] or "")[:25],
                  l["account_type"], " RECONCILED" if l["reconciled"] else ""))
    print("  counterpart account types:", dict(types))
su.cr.rollback()
