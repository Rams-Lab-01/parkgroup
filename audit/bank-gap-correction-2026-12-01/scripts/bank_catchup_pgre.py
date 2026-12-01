"""PGRE -> Odoo catch-up of the November entries of four bank journals, ahead of their statement reconciliation.

The PGRE sync is off since 23 Nov. For each Odoo bank journal below, the PGRE journal of the same name and company
is found, every posted PGRE line on its bank account from FROM to TO is listed, and the payments / entries behind
them that have no Odoo binding yet are applied through the sync's own applier (read-only PGRE calls, duplicate
guards, bindings, hold lists respected). Customer invoices are never on a bank account, so the owner's rule (no
customer invoice mirrored) holds. Run in `odoo shell`: rolls back unless COMMIT=1.
"""
import os
import re

from odoo.addons.sgc_pgre_sync.services import specs
from odoo.addons.sgc_pgre_sync.services.applier import PgreApplier
from odoo.addons.sgc_pgre_sync.services.pgre_remote import PgreRemote

COMMIT = os.environ.get("COMMIT") == "1"
FROM, TO = os.environ.get("FROM", "2026-11-01"), os.environ.get("TO", "2026-12-01")
JOURNALS = [int(j) for j in os.environ.get("JOURNALS", "225,516,376,310").split(",")]
su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids,  # noqa: F821
                           "tracking_disable": True, "mail_notrack": True, "mail_create_nolog": True})
Binding, Param = su["pgre.sync.binding"], su["ir.config_parameter"]


def key(name):
    return re.sub(r"[^a-z0-9]", "", (name or "").lower()).replace("llc", "").replace("opc", "")


remote = PgreRemote.from_env(su)
remote.authenticate()
applier = PgreApplier(su, remote, dry_run=False)
pgre_journals = list(remote.search_read("account.journal", [("type", "=", "bank")],
                                        ["name", "code", "company_id", "default_account_id"]))
print("PGRE RAK journals:", [(j["id"], j["name"], j["company_id"][1]) for j in pgre_journals if "rak" in j["name"].lower()])

held = {m: {int(i) for i in (Param.get_param(f"pgre_sync.hold.{m}") or "").replace(" ", "").split(",") if i.isdigit()}
        for m in ("account.move", "account.payment")}
for jid in JOURNALS:
    journal = su["account.journal"].browse(jid)
    twins = [j for j in pgre_journals if j["name"].strip().lower() == journal.name.strip().lower()
             and key(j["company_id"][1]) == key(journal.company_id.name)]
    if len(twins) != 1:
        print("JOURNAL", jid, journal.name, journal.company_id.name, "-> PGRE twin not unique:",
              [(j["id"], j["company_id"][1]) for j in twins])
        continue
    twin = twins[0]
    lines = list(remote.search_read("account.move.line", [
        ("account_id", "=", twin["default_account_id"][0]), ("parent_state", "=", "posted"),
        ("date", ">=", FROM), ("date", "<=", TO)], ["move_id", "payment_id", "date", "balance"]))
    pay_ids = sorted({l["payment_id"][0] for l in lines if l["payment_id"]})
    move_ids = sorted({l["move_id"][0] for l in lines if not l["payment_id"]})
    new_pay = [i for i in pay_ids if not Binding.get_binding("account.payment", i) and i not in held["account.payment"]]
    new_move = [i for i in move_ids if not Binding.get_binding("account.move", i) and i not in held["account.move"]]
    print("JOURNAL %s %s / %s <- PGRE #%s: %d lines (net %.2f), payments %d (new %d), entries %d (new %d)" % (
        jid, journal.name, journal.company_id.name, twin["id"], len(lines), sum(l["balance"] for l in lines),
        len(pay_ids), len(new_pay), len(move_ids), len(new_move)))
    for model, ids in (("account.payment", new_pay), ("account.move", new_move)):
        if ids:
            rows = remote.read(model, ids, specs.source_fields(model))
            print("   apply", model, applier.apply_records(model, rows))
    su.flush_all()

su.cr.execute("""select j.id, count(*), round(sum(l.balance), 2) from account_move_line l join account_move m on m.id = l.move_id
                 join account_journal j on j.default_account_id = l.account_id and j.company_id = l.company_id
                 where j.id = any(%s) and m.state = 'posted' and l.date between %s and %s group by 1 order by 1""",
              [JOURNALS, FROM, TO])
print("Odoo bank lines now (journal, count, net):", su.cr.fetchall())
if COMMIT:
    su.cr.commit()
    print("COMMITTED")
else:
    su.cr.rollback()
    print("DRY RUN: rolled back")
