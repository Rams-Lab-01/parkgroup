"""Owner rule 2 Dec 2026: an entry that PGRE cancelled, or that PGRE does not hold at all, is removed from
sgc_mt_parkgroup (it was probably deleted in PGRE). Sets come from delsets.py (read-only):
  A = cancelled in PGRE (same number in the same company, or bound to a cancelled PGRE payment)
  B = not in PGRE under any number, binding or identical content (company, date, amounts)
Kept by design: Odoo's own installment/contract invoices, bank statement lines, entries bound to a live PGRE record.
DEL json {"A": [...], "B": [...]}. Per entry: skip if locked; unreconcile; payments go through their payment record;
sync bindings pointing at the entry are dropped. Run in `odoo shell`; rolls back unless COMMIT=1.
"""
import json
import os

su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids})  # noqa: F821
S = json.load(open(os.environ.get("DEL", "/tmp/del_sets.json")))
Move, Bind = su["account.move"], su["pgre.sync.binding"]
ids = S["A"] + S["B"]
moves = Move.browse(ids).exists()
assert len(moves) == len(ids), "plan out of date: %d of %d exist" % (len(moves), len(ids))
assert set(moves.mapped("state")) == {"posted"}
assert not moves.filtered("statement_line_id"), "a bank statement line is in the set"
locked = lambda m: any(d and m.date <= d for c in m.company_id.parent_ids for d in (c.fiscalyear_lock_date, c.hard_lock_date))
skip = moves.filtered(locked)
todo = moves - skip
pays = todo.mapped("origin_payment_id")
n_bind = Bind.search([("model", "=", "account.move"), ("vps_id", "in", todo.ids)])
n_bind |= Bind.search([("model", "=", "account.payment"), ("vps_id", "in", pays.ids)])
nb = len(n_bind)
n_bind.unlink()
todo.line_ids.remove_move_reconcile()
# intercompany module links (its 4 wrong agency posts of 27 Nov, 41,626.72, are in B): drop the link records
ic = su["intercompany.document"].search(["|", ("counterpart_move_id", "in", todo.ids), ("origin_move_id", "in", todo.ids)]) \
    if "intercompany.document" in su else su["res.partner"].browse()
nic = len(ic)
ic.unlink()
Pay = su["account.payment"]
done, failed = 0, []
for m in todo:
    try:
        with su.cr.savepoint():
            p = m.origin_payment_id or Pay.search([("move_id", "=", m.id)])
            if p:
                p.action_draft()  # drafts its entry too
                p.with_context(force_delete=True).unlink()
            else:
                m.button_draft()
            if m.exists():
                m.with_context(force_delete=True).unlink()
            done += 1
    except Exception as e:  # noqa: BLE001 - reported per entry, nothing half-done (savepoint)
        failed.append((m.name, str(e).splitlines()[0][:120]))
su.flush_all()
print("planned", len(ids), "| deleted", done, "| skipped (locked)", len(skip), "| failed", len(failed), "| bindings dropped", nb, "| intercompany links dropped", nic)
for n in skip.mapped("name"):
    print("   locked:", n)
for f in failed:
    print("   failed:", f)
if os.environ.get("COMMIT") == "1":
    su.cr.commit()
    print("COMMITTED")
else:
    su.cr.rollback()
    print("ROLLED BACK")
