"""Correct the statement journals' bank accounts so Odoo carries what PGRE (= the bank) carries. Run in `odoo shell`
after bank_trace_vs_pgre.py wrote /tmp/bank_trace_<j>.csv. Rolls back unless COMMIT=1; the dry run re-runs the trace
on the corrected state (written to /tmp/bank_trace_after_<j>.csv) before rolling back.

  A  DUP        unbound migration copy of an entry Odoo already has bound to PGRE: cancelled, only when a bound posted
                entry of the same company and date has exactly the same lines and nothing on it is reconciled.
  B  MISSING    PGRE line with no binding. The 9 Oct migration loaded most of these entries (same name and date) but
                put the bank line on the parent chart's account of the same name (e.g. 'UBL Bank - PBR1' id 2241)
                instead of the journal's own account: that line is moved to the journal's account (names must agree).
                An entry Odoo has not loaded at all is copied through the sync's applier (hold lists respected).
  C  ELSEWHERE  PGRE line whose entry is bound and carries the same name in Odoo, but whose Odoo bank line sits on
                another cash account (moved to the journal's), or, for a payment dated up to CUTOFF, on the Outstanding
                account where no statement will ever match it (moved to the bank, like the payment's outstanding
                account). A bound copy that is gone or cancelled is treated as in B, never re-created.
  D  ODOO_ONLY  Odoo entry bound to a PGRE entry that PGRE has since deleted or cancelled (e.g. PGRE's September
                statement lines, bank against suspense): cancelled, unless reconciled or a payment.
Everything not changed is printed as HELD with the reason, for the owner.
"""
import csv
import glob
import os
from collections import Counter, defaultdict

from odoo.addons.sgc_pgre_sync.services import specs
from odoo.addons.sgc_pgre_sync.services.applier import PgreApplier
from odoo.addons.sgc_pgre_sync.services.pgre_remote import PgreRemote

COMMIT = os.environ.get("COMMIT") == "1"
PHASES = os.environ.get("PHASES", "ABC")
CUTOFF = os.environ.get("CUTOFF", "2026-10-31")   # statements start in November: older items belong on the bank
NOTE = "Bank correction of 1 Dec 2026 (Odoo against PGRE and the bank statement)"
su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids,  # noqa: F821
                           "tracking_disable": True, "mail_notrack": True, "mail_create_nolog": True})
Param, Binding = su["ir.config_parameter"], su["pgre.sync.binding"]
rows = defaultdict(list)   # journal id -> trace rows
for path in sorted(glob.glob("/tmp/bank_trace_[0-9]*.csv")):
    rows[int(path[-7:-4])] = list(csv.DictReader(open(path)))
held = {m: {int(i) for i in (Param.get_param(f"pgre_sync.hold.{m}") or "").replace(" ", "").split(",") if i.isdigit()}
        for m in ("account.move", "account.payment")}
remote = PgreRemote.from_env(su)
remote.authenticate()
applier = PgreApplier(su, remote, dry_run=False)
total = defaultdict(float)


def repoint(line, account, why):
    old = line.account_id
    used.add(line.id)
    line.with_context(skip_account_move_synchronization=True).write({"account_id": account.id})
    payment = line.move_id.origin_payment_id
    if payment and payment.outstanding_account_id == old:
        payment.outstanding_account_id = account
    line.move_id.message_post(body="%s: bank line %.2f moved from %s to %s (%s)." % (
        NOTE, line.balance, old.display_name, account.display_name, why))


su.cr.execute("select vps_id from pgre_sync_binding where model = 'account.move' and vps_id is not null")
bound = {r[0] for r in su.cr.fetchall()}
su.cr.execute("select p.move_id from account_payment p join pgre_sync_binding b on b.vps_id = p.id and b.model = 'account.payment'")
bound |= {r[0] for r in su.cr.fetchall()}
used = set()
su.cr.execute("select model, pgre_id, vps_id from pgre_sync_binding where model in ('account.move','account.payment') and vps_id is not null")
copies = defaultdict(list)
for m, p, v in su.cr.fetchall():
    copies[(m, p)].append(v)


def copy_of(key):
    """The Odoo entry bound to this PGRE key: the posted one when several bindings exist, else any that still exists."""
    model, pid = key.split(":")
    recs = su[model].browse(copies.get((model, int(pid)), [])).exists()
    moves = recs.move_id if model == "account.payment" else recs
    if not moves and model == "account.payment":   # the payment's entry may be bound as a move instead (as in the trace)
        move_id = remote.read("account.payment", [int(pid)], ["move_id"])[0]["move_id"]
        moves = su["account.move"].browse(copies.get(("account.move", move_id and move_id[0]), [])).exists()
    return (moves.filtered(lambda m: m.state == "posted") or moves)[:1]


def fallback(journal, date, amount):
    """An unbound posted line of this company, date and amount whose bank line sits on the same-name account (or, up
    to CUTOFF, on its payment's Outstanding account): the migration's copy of a PGRE line whose own copy is gone."""
    bank = journal.default_account_id
    cands = su["account.move.line"].search([("company_id", "=", journal.company_id.id), ("date", "=", date),
                                            ("parent_state", "=", "posted"), ("move_id", "not in", list(bound)),
                                            ("id", "not in", list(used)), ("account_id", "!=", bank.id),
                                            ("account_id.account_type", "in", ("asset_cash", "asset_current"))])
    cands = cands.filtered(lambda l: round(l.balance - float(amount), 2) == 0 and not (l.matched_debit_ids or l.matched_credit_ids) and (
        l.account_id.name.lower() == bank.name.lower() or (date <= CUTOFF and l.move_id.origin_payment_id.outstanding_account_id == l.account_id)))
    return cands if len(cands) == 1 else None


def pick(lines, amount, ok):
    """The one unreconciled line of this amount on an acceptable account, or None."""
    hits = lines.filtered(lambda l: round(l.balance - float(amount), 2) == 0 and ok(l) and not l.reconciled
                          and not (l.matched_debit_ids or l.matched_credit_ids))
    return hits if len(hits) == 1 else None


if "A" in PHASES:
    print("== A: duplicate copies")
    sig = lambda m: sorted((l.account_id.id, round(l.balance, 2)) for l in m.line_ids)
    dup_ids = sorted({int(r["odoo_move_id"]) for rs in rows.values() for r in rs if r["class"] == "DUP"})
    for move in su["account.move"].browse(dup_ids):
        twins = su["account.move"].search([("id", "in", list(bound)), ("company_id", "=", move.company_id.id),
                                           ("date", "=", move.date), ("state", "=", "posted")]).filtered(lambda t: sig(t) == sig(move))
        if move.id in bound or move.state != "posted":
            print("  HELD A %s %s: bound or not posted" % (move.id, move.name))
            continue
        if not twins:
            print("  HELD A %s %s %s: no bound entry with the same lines" % (move.id, move.name, move.date))
            continue
        twin, free = twins[0], twins[0].line_ids
        pairs = []   # (dup line, twin line) on the same account and amount
        for l in move.line_ids:
            t = free.filtered(lambda x: x.account_id == l.account_id and round(x.balance - l.balance, 2) == 0)[:1]
            free -= t
            pairs.append((l, t))
        if any((t.matched_debit_ids or t.matched_credit_ids) and (l.matched_debit_ids or l.matched_credit_ids) for l, t in pairs):
            print("  HELD A %s %s: both copies reconciled" % (move.id, move.name))
            continue
        before = {}
        for l, t in pairs:
            if l.partner_id and not t.partner_id:
                t.partner_id = l.partner_id
            counter = (l.matched_debit_ids.debit_move_id | l.matched_credit_ids.credit_move_id) - l
            if counter:
                before.update({c.move_id: c.move_id.amount_residual for c in counter})
                l.remove_move_reconcile()
                (t | counter).reconcile()
        move.button_draft()
        move.button_cancel()
        move.message_post(body="%s: cancelled as a duplicate copy of %s (bound to PGRE)%s." % (
            NOTE, twin.name, ", its reconciliation moved to that entry" if before else ""))
        bad = {m.name: (b, m.amount_residual) for m, b in before.items() if round(m.amount_residual - b, 2)}
        if bad:
            raise ValueError("residual changed after moving the reconciliation of %s: %s" % (move.name, bad))
        total["A cancelled"] += 1
        print("  CANCELLED %s %s %s = twin %s%s" % (move.id, move.name, move.date, twin.name,
              " | reconciliation moved: " + ", ".join("%s residual %.2f" % (m.name, m.amount_residual) for m in before) if before else ""))

if "B" in PHASES:
    print("== B: PGRE lines with no Odoo copy on the bank account")
    for jid, rs in rows.items():
        journal = su["account.journal"].browse(jid)
        bank = journal.default_account_id
        same_name = lambda l: l.account_id != bank and l.account_id.name.lower() == bank.name.lower()
        missing = defaultdict(list)
        gone = set()   # bound, but the bound copy is deleted, cancelled or in another company: never re-created here
        for r in rs:
            if r["class"] == "MISSING":
                missing[r["pgre_key"]].append(r)
            elif r["class"] == "ELSEWHERE":
                move = copy_of(r["pgre_key"])
                if not move or move.state != "posted" or move.company_id != journal.company_id:
                    missing[r["pgre_key"]].append(r)
                    gone.add(r["pgre_key"])
        to_create = defaultdict(list)
        for key, lines in missing.items():
            model, pid = key.split(":")
            pid = int(pid)
            if pid in held[model]:
                print("  HELD B J%s %s %s: on the PGRE hold list" % (jid, key, lines[0]["pgre_move"]))
                continue
            if model == "account.payment" and key not in gone:
                hits = [fallback(journal, r["date"], r["amount"]) for r in lines]
                if all(hits) and len({h.id for h in hits}) == len(hits):
                    for h in hits:
                        repoint(h, bank, "PGRE payment %s, unbound copy %s of the same date and amount" % (lines[0]["pgre_move"].split(" ")[0], h.move_id.name))
                        total["B moved J%s" % jid] += h.balance
                else:
                    to_create[model].append(pid)
                continue
            if model == "account.payment":
                rec = remote.read("account.payment", [pid], ["move_id"])[0]
                rec = remote.read("account.move", [rec["move_id"][0]], ["name", "date", "company_id", "ref"])[0]
            else:
                rec = remote.read("account.move", [pid], ["name", "date", "company_id", "ref"])[0]
            company_id = applier.resolve_company(rec["company_id"]).id
            twin = applier.find_migrated_twin(rec["name"], company_id, ("entry",), date=rec["date"])
            if not twin and (rec["ref"] or "").startswith("Was "):   # PGRE renamed it; the migration loaded the old name
                twin = applier.find_migrated_twin(rec["ref"][4:].split(" ")[0], company_id, ("entry",), date=rec["date"])
            if not twin and rec["ref"]:   # last: the one unbound entry of that day whose reference is the PGRE reference
                twin = su["account.move"].search([("company_id", "=", company_id), ("date", "=", rec["date"]), ("state", "=", "posted"),
                                                  ("id", "not in", list(bound)), ("ref", "=ilike", "[%] " + rec["ref"][:40] + "%")])
                twin = twin if len(twin) == 1 else su["account.move"]
            if not twin:
                hits = [fallback(journal, r["date"], r["amount"]) for r in lines]
                if all(hits) and len({h.id for h in hits}) == len(hits):
                    for h in hits:
                        repoint(h, bank, "PGRE %s, unbound copy %s of the same date and amount" % (rec["name"], h.move_id.name))
                        total["B moved J%s" % jid] += h.balance
                elif key in gone:
                    print("  HELD B J%s %s %s: its bound copy is gone or cancelled, and no single unbound copy is left" % (jid, key, rec["name"]))
                else:
                    to_create[model].append(pid)
                continue
            chosen = []   # PGRE may repeat an amount (3 x 40,000): the twin must carry exactly as many same-name lines of it
            for amount, n in Counter(round(float(r["amount"]), 2) for r in lines).items():
                cands = twin.line_ids.filtered(lambda l: same_name(l) and round(l.balance - amount, 2) == 0
                                               and not (l.matched_debit_ids or l.matched_credit_ids))
                if len(cands) == n:
                    chosen.extend(cands)
            if len(chosen) != len(lines):
                hits = [fallback(journal, r["date"], r["amount"]) for r in lines]
                if all(hits) and len({h.id for h in hits}) == len(hits):
                    for h in hits:
                        repoint(h, bank, "PGRE %s, unbound copy %s of the same date and amount" % (rec["name"], h.move_id.name))
                        total["B moved J%s" % jid] += h.balance
                    continue
                print("  HELD B J%s %s %s: migrated as %s, but not with one '%s' line per PGRE amount" % (jid, key, rec["name"], twin.name, bank.name))
                continue
            for line in chosen:
                repoint(line, bank, "PGRE %s, migrated as %s" % (rec["name"], twin.name))
                total["B moved J%s" % jid] += line.balance
        for model, ids in to_create.items():
            res = applier.apply_records(model, remote.read(model, ids, specs.source_fields(model)))
            print("  J%s copy %s %s: %s" % (jid, model, ids, res))
            total["B created"] += res.get("created", 0)
        su.flush_all()

if "C" in PHASES:
    print("== C: bound entries whose bank line is elsewhere")
    for jid, rs in rows.items():
        journal = su["account.journal"].browse(jid)
        bank = journal.default_account_id
        for r in rs:
            if r["class"] != "ELSEWHERE":
                continue
            move = copy_of(r["pgre_key"])
            if not move or move.state != "posted" or move.company_id != journal.company_id:
                continue   # handled in B
            payment = move.origin_payment_id
            same_entry = move.name == r["pgre_move"].split(" ")[0]   # pair by name, not by binding alone
            hit = pick(move.line_ids, r["amount"], lambda l: l.account_id != bank and l.account_id.account_type == "asset_cash") if same_entry else None
            why = "on %s in Odoo, on this bank in PGRE" % (hit.account_id.display_name if hit else "")
            if hit is None and same_entry and payment and r["date"] <= CUTOFF:
                hit = pick(move.line_ids, r["amount"], lambda l: l.account_id == payment.outstanding_account_id != bank)
                why = "outstanding account, dated before the statements start"
            if hit is None:
                hit = fallback(journal, r["date"], r["amount"])
                why = "unbound copy %s" % (hit.move_id.name if hit else "")
            if hit is None:
                print("  HELD C J%s %s %s %s: %s has no movable line of this amount (%s)" % (
                    jid, r["date"], r["amount"], r["pgre_move"][:30], move.name, r["detail"][:60]))
                continue
            repoint(hit, bank, "PGRE %s, %s" % (r["pgre_move"].split(" ")[0], why))
            total["C moved J%s" % jid] += hit.balance
    su.flush_all()

if "D" in PHASES:
    print("== D: Odoo-only entries whose PGRE source is deleted or cancelled")
    for jid, rs in rows.items():
        keys = defaultdict(set)   # PGRE key -> Odoo moves bound to it
        for r in rs:
            if r["class"] == "ODOO_ONLY" and "bound to PGRE " in r["detail"]:
                keys[r["detail"].split("bound to PGRE ")[1].split(",")[0]].add(int(r["odoo_move_id"]))
        by_model = defaultdict(list)
        for k in keys:
            by_model[k.split(":")[0]].append(int(k.split(":")[1]))
        state = {}
        for model, ids in by_model.items():
            found = {x["id"]: x["state"] for x in remote.read(model, ids, ["state"])}
            state.update({"%s:%s" % (model, i): found.get(i, "deleted") for i in ids})
        for k, move_ids in keys.items():
            for move in su["account.move"].browse(sorted(move_ids)):
                rec = move.line_ids.filtered(lambda l: l.matched_debit_ids or l.matched_credit_ids or l.statement_line_id)
                if state[k] not in ("deleted", "cancel") or move.state != "posted" or rec or move.origin_payment_id:
                    print("  HELD D J%s %s %s: PGRE %s is %s%s" % (jid, move.name, move.date, k, state[k],
                          ", reconciled or a payment in Odoo" if rec or move.origin_payment_id else ""))
                    continue
                move.button_draft()
                move.button_cancel()
                move.message_post(body="%s: cancelled, its PGRE source %s is %s in PGRE." % (NOTE, k, state[k]))
                total["D cancelled J%s" % jid] += 1
    su.flush_all()

print("TOTALS", dict(total))
if COMMIT:
    su.cr.commit()
    print("COMMITTED")
else:
    os.environ["OUT"] = "/tmp/bank_trace_after_"
    exec(open("/tmp/bank_trace_vs_pgre.py").read())   # re-trace the corrected state, then roll back
    print("DRY RUN: rolled back")
