"""Refresh Odoo copies that PGRE changed after they were copied, through the sync's own applier.

R3 (json):
  stale  [[pgre_id, odoo_move_id], ...]  migrated copy of a PGRE entry PGRE edited later (the applier refuses to
         create a second copy): the stale copy is deleted, the PGRE entry is applied fresh, and the stale copy's
         reconciliations are re-made on the new entry (same account and partner).
  force  [pgre_id, ...]  bound copy that differs from PGRE although the binding says up to date: the binding's
         source date is cleared so the applier re-applies the PGRE version (source wins).
  pays   [pgre payment id, ...]  payments parked for a missing journal.
Creates PGRE's 'Noqoodi' bank journal in PARK RESIDENCY (company 1) when missing (owner: follow PGRE journals).
Run in `odoo shell`; rolls back unless COMMIT=1.
"""
import json
import os
import re

from odoo.addons.sgc_pgre_sync.services import specs
from odoo.addons.sgc_pgre_sync.services.applier import PgreApplier
from odoo.addons.sgc_pgre_sync.services.pgre_remote import PgreRemote

su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids})  # noqa: F821
R = json.load(open(os.environ.get("R3", "/tmp/round3.json")))
remote = PgreRemote.from_env(su)
remote.authenticate()
Move, Line, Bind = su["account.move"], su["account.move.line"], su["pgre.sync.binding"]

J = su["account.journal"].search([("company_id", "=", 1), ("name", "=", "Noqoodi")])
if not J:
    acc = su["account.account"].browse(1026)
    assert acc.name == "Noqodi Wallet- IC3" and acc.account_type == "asset_cash"
    J = su["account.journal"].create({"name": "Noqoodi", "code": "BNK17", "type": "bank", "company_id": 1,
                                       "default_account_id": acc.id})
    print("journal created", J.code)

# stale migrated copies: identity = PGRE number, then delete
pg = {r["id"]: r for r in remote.search_read("account.move", [("id", "in", [p for p, _ in R["stale"]])], ["name", "ref"])}
keep = []
for pid, vid in R["stale"]:
    m = Move.browse(vid)
    legacy = {re.sub(r"\s*\[\w+\]$", "", m.name or "").strip()} | set(re.findall(r"Old Name:\s*(\S+)", m.ref or ""))
    assert m.state == "posted" and not m.statement_line_id and not m.origin_payment_id, (vid, m.state)
    assert not Bind.search_count([("model", "=", "account.move"), ("vps_id", "=", vid)]), vid
    if not (pg[pid]["name"] in legacy or any(l and l in (pg[pid]["ref"] or "") for l in legacy)):
        print("skipped, no number identity:", m.name, "vs PGRE", pg[pid]["name"])   # e.g. Odoo-native fee invoice
        continue
    cps = []
    for l in m.line_ids:
        for p in l.matched_debit_ids | l.matched_credit_ids:
            o = p.credit_move_id if p.debit_move_id == l else p.debit_move_id
            if o.move_id != m:
                cps.append((l.account_id.id, l.partner_id.id, o.id))
    # branches inherit the parent's lock (64-68 are branches of 58)
    locked = lambda x: any(d and x.date <= d for c in x.company_id.parent_ids for d in (c.fiscalyear_lock_date, c.hard_lock_date))
    if locked(m) or any(locked(Line.browse(o).move_id) for _, _, o in cps):
        print("skipped, touches a locked period:", m.name)
        continue
    keep.append((pid, cps))
R["stale"] = [(p, v) for p, v in R["stale"] if p in {k for k, _ in keep}]
stale = Move.browse([v for _, v in R["stale"]])
stale.line_ids.remove_move_reconcile()
stale.button_draft()
stale.with_context(force_delete=True).unlink()
print("stale copies deleted", len(R["stale"]))

for pid in R["force"]:
    Bind.search([("model", "=", "account.move"), ("pgre_id", "=", pid)]).write({"source_write_date": False})

applier = PgreApplier(su, remote, dry_run=False)
for model, ids in (("account.move", [p for p, _ in R["stale"]] + R["force"]), ("account.payment", R["pays"])):
    rows = list(remote.search_read(model, [("id", "in", ids)] + specs.source_domain(model) + specs.poll_domain(model),
                                   specs.source_fields(model), order=specs.source_order(model),
                                   context=specs.source_context(model)))
    print(model, "asked", len(ids), "read", len(rows), applier.apply_records(model, rows))

rematched = missing = 0
for pid, cps in keep:
    b = Bind.search([("model", "=", "account.move"), ("pgre_id", "=", pid)], limit=1)
    new = Move.browse(b.vps_id) if b else Move
    for acc, partner, oid in cps:
        o = Line.browse(oid)
        nl = new.line_ids.filtered(lambda x: x.account_id.id == acc and x.partner_id.id == partner and not x.reconciled)[:1]
        if nl and not o.reconciled and acc and su["account.account"].browse(acc).reconcile:
            (nl | o).reconcile()
            rematched += 1
        else:
            missing += 1
su.flush_all()
print("reconciliations re-made", rematched, "| left open", missing)
if os.environ.get("COMMIT") == "1":
    su.cr.commit()
    print("COMMITTED")
else:
    su.cr.rollback()
    print("ROLLED BACK")
