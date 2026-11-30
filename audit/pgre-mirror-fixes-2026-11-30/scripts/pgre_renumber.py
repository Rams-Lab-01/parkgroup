"""One-time fix: synced records get their PGRE number; sync copies of migrated receipts are removed.

Runs in `odoo shell` (env in scope). Reads <PGNUM_DIR>/pgre_names.csv (model,pgre_id,name,date,state,amount,partner,move_id) and
pgre_lines.csv (move_id,account,balance) from the PGRE copy. Rolls back unless COMMIT=1. Prints OUT lines and writes <PGNUM_OUT>/report.json.

1. Duplicates: a bound, posted sync payment whose PGRE payment is already booked by the 9 Oct migration
   (posted, unbound, same company, date, amount and partner, named <PGRE number> or ref "Old Name: <PGRE number>",
   booking the same accounts and amounts as PGRE, and Odoo holding more posted entries than PGRE for that company,
   date and amount) is removed with its binding; invoices it was matched to are matched to the migrated entry instead when that one is still open.
2. Renumber: every bound payment/entry takes its PGRE number. Two passes (temporary names first) because the
   posted-name index is per journal and cannot be deferred; a number held by an unbound record is skipped.
   Migrated records whose PGRE number is only in "Old Name:" take it too. Customer invoices keep Odoo's numbers;
   cancelled copies never take a number a posted record has.
3. Intercompany exception names follow the new payment numbers.
"""
import csv
import json
import os
import re

D = os.environ.get("PGNUM_DIR", "/mnt/overlay/pgnum")
OUT = os.environ.get("PGNUM_OUT", D)
COMMIT = os.environ.get("COMMIT") == "1"
REC_TYPES = ("asset_receivable", "liability_payable")
cr = env.cr  # noqa: F821
Move, Pay = env["account.move"].sudo(), env["account.payment"].sudo()  # noqa: F821
Binding = env["pgre.sync.binding"].sudo()  # noqa: F821
src = {(r["model"], int(r["pgre_id"])): r for r in csv.DictReader(open(f"{D}/pgre_names.csv", encoding="utf-8"))}
pgre_fp = {}   # PGRE move id -> {account name: balance}
for r in csv.DictReader(open(f"{D}/pgre_lines.csv", encoding="utf-8")):
    pgre_fp.setdefault(int(r["move_id"]), {})[r["account"]] = round(float(r["balance"]), 2)


def fingerprint(move):
    fp = {}
    for l in move.line_ids:
        fp[l.account_id.name] = round(fp.get(l.account_id.name, 0.0) + l.balance, 2)
    return {k: v for k, v in fp.items() if v}


pgre_count = {}   # (Odoo company, date, amount) -> posted PGRE entries; partner left out, spellings differ
for r in src.values():
    if r["model"] == "account.move" and r["state"] == "posted":
        k = (int(r["company"]), r["date"], round(float(r["amount"] or 0), 2))
        pgre_count[k] = pgre_count.get(k, 0) + 1


def odoo_count(move):
    same = Move.search([("company_id", "=", move.company_id.id), ("state", "=", "posted"), ("date", "=", move.date),
                        ("amount_total", "=", move.amount_total)])
    return len(same)


report = {"held_duplicates": [], "pgre_double_booked": [], "removed": [], "rematched": [], "reopened": [], "skipped_names": []}


def out(*a):
    print("OUT", *a, flush=True)


def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def trial_balance():
    cr.execute("""select m.company_id, l.account_id, round(sum(l.balance), 2) from account_move_line l
                  join account_move m on m.id = l.move_id where m.state = 'posted' group by 1, 2""")
    return {(c, a): float(b) for c, a, b in cr.fetchall()}


def old_name(ref):
    m = re.search(r"Old Name: ([^ |]+)", ref or "")
    return m and m.group(1)


tb_before = trial_balance()

# 1. duplicates ------------------------------------------------------------------------------------------------
def bound_move(b):
    rec = (Pay if b.model == "account.payment" else Move).browse(b.vps_id).exists()
    return rec, (rec.move_id if b.model == "account.payment" else rec)


bindings = Binding.search([("model", "in", ("account.payment", "account.move"))])
bound_ids = {bound_move(b)[1].id for b in bindings} - {False}
for b in bindings:
    rec, move = bound_move(b)
    s = src.get((b.model, b.pgre_id))
    if not move or not s or s["state"] != "posted" or move.state != "posted"             or move.move_type in ("out_invoice", "out_refund"):
        continue
    amount = float(s["amount"])
    twins = Move.search([("company_id", "=", move.company_id.id), ("id", "!=", move.id), ("state", "=", "posted"),
                         ("date", "=", s["date"]), "|", ("name", "=", s["name"]),
                         ("ref", "ilike", f"Old Name: {s['name']}")])
    twins = twins.filtered(lambda t: t.id not in bound_ids and abs(t.amount_total - amount) < 0.01
                           and (t.name == s["name"] or old_name(t.ref) == s["name"]))
    if not twins:
        continue
    row = {"copy": move.name, "model": b.model, "pgre": s["name"], "amount": move.amount_total, "date": str(move.date),
           "partner": move.partner_id.name, "twin": twins.mapped("name")}
    if len(twins) > 1 or norm(twins.partner_id.name) != norm(move.partner_id.name):
        report["held_duplicates"].append(dict(row, why="several twins" if len(twins) > 1 else
                                               f"twin partner {twins.partner_id.name}"))
        continue
    key = (move.company_id.id, str(move.date), round(move.amount_total, 2))
    if odoo_count(move) <= pgre_count.get(key, 0):   # Odoo holds no more copies than PGRE: not ours to remove
        if pgre_count.get(key, 0) > 1:
            report["pgre_double_booked"].append(dict(row, pgre_copies=pgre_count[key]))
        else:
            report["held_duplicates"].append(dict(row, why="PGRE has as many records as Odoo"))
        continue
    want_fp = pgre_fp.get(int(s["move_id"]), {})
    if fingerprint(twins) != want_fp:   # keep the copy unless the migrated twin books what PGRE books
        report["held_duplicates"].append(dict(
            row, why="twin accounts differ from PGRE" + (" (the sync copy matches PGRE)" if fingerprint(move) == want_fp else ""),
            pgre_accounts=want_fp, twin_accounts=fingerprint(twins), copy_accounts=fingerprint(move)))
        continue
    lines = move.line_ids.filtered(lambda l: l.account_id.account_type in REC_TYPES)
    counter = (lines.matched_debit_ids.debit_move_id | lines.matched_credit_ids.credit_move_id) - lines
    open_twin = twins.line_ids.filtered(lambda l: l.account_id.account_type in REC_TYPES and not l.reconciled)
    if any(not open_twin.filtered(lambda l, c=c: l.account_id == c.account_id and l.partner_id == c.partner_id)
           for c in counter):   # removing the copy would leave an invoice unpaid that the migrated entry cannot pay
        report["held_duplicates"].append(dict(row, why="copy pays invoice(s) %s; migrated entry cannot take them over"
                                               % ", ".join(counter.move_id.mapped("name"))))
        continue
    try:
        with cr.savepoint():   # anything else still pointing at the copy (an intercompany document...) holds it
            if counter:
                lines.remove_move_reconcile()
            if b.model == "account.payment":
                rec.action_draft()
                rec.unlink()
            else:
                move.button_draft()
            if move.exists():
                move.unlink()
            b.unlink()
            env.flush_all()  # noqa: F821
    except Exception as exc:  # noqa: BLE001
        env.invalidate_all()  # noqa: F821
        report["held_duplicates"].append(dict(row, why=str(exc).splitlines()[0][:200]))
        continue
    report["removed"].append(row)
    for inv_line in counter.filtered(lambda l: not l.reconciled):
        pair = twins.line_ids.filtered(lambda l: l.account_id == inv_line.account_id and not l.reconciled
                                       and l.partner_id == inv_line.partner_id and l.balance * inv_line.balance < 0)
        key = "rematched" if pair else "reopened"
        if pair:
            (inv_line | pair).reconcile()
        report[key].append({"invoice": inv_line.move_id.name, "copy": row["copy"], "twin": twins.name,
                            "residual": inv_line.move_id.amount_residual})
env.flush_all()  # noqa: F821
out("duplicates removed", len(report["removed"]), "held", len(report["held_duplicates"]),
    "PGRE double-booked", len(report["pgre_double_booked"]),
    "invoices rematched", len(report["rematched"]), "reopened", len(report["reopened"]))

# 2. renumber --------------------------------------------------------------------------------------------------
targets = {}  # move id -> PGRE name
for b in Binding.search([("model", "in", ("account.payment", "account.move"))]):
    s = src.get((b.model, b.pgre_id))
    rec = (Pay if b.model == "account.payment" else Move).browse(b.vps_id).exists()
    move = rec.move_id if b.model == "account.payment" else rec
    if not s or not move or not move.name or move.name == "/" or s["name"] in ("/", ""):
        continue
    if move.move_type in ("out_invoice", "out_refund"):   # Odoo's own invoicing; numbers already sent to buyers
        continue
    if targets.get(move.id, s["name"]) != s["name"]:
        report["skipped_names"].append({"move": move.name, "why": f"bound to two PGRE numbers {targets[move.id]} / {s['name']}"})
        targets[move.id] = None
        continue
    targets[move.id] = s["name"]
targets = {k: v for k, v in targets.items() if v}
# migrated records: number from Odoo's counter, PGRE number kept only as "Old Name:" in the ref
pgre_key = {(r["name"], r["date"], round(float(r["amount"] or 0), 2)) for r in src.values()}
bound_ids = {bound_move(b)[1].id for b in Binding.search([("model", "in", ("account.payment", "account.move"))])}
claimed = set(targets.values())
for m in Move.search([("ref", "like", "Old Name:"), ("move_type", "not in", ("out_invoice", "out_refund"))]):
    x = old_name(m.ref)
    if m.id in bound_ids or m.id in targets or not x or m.name == x or x in claimed:
        continue
    if (x, str(m.date), round(m.amount_total, 2)) in pgre_key:
        targets[m.id] = x
        claimed.add(x)
moves = Move.browse(list(targets))
by_journal_name = {}
for m in moves:
    by_journal_name.setdefault((m.journal_id.id, targets[m.id]), []).append(m.id)
cr.execute("select id, journal_id, name from account_move where state = 'posted' and name = any(%s)",
           [list(set(targets.values()))])
holders = {(j, n): i for i, j, n in cr.fetchall()}
rename = {}
for m in moves:
    want = targets[m.id]
    if m.name == want:
        continue
    holder = holders.get((m.journal_id.id, want))
    rivals = Move.browse(by_journal_name[(m.journal_id.id, want)])
    posted_rivals = rivals.filtered(lambda r: r.state == "posted")
    if len(posted_rivals) > 1:
        report["skipped_names"].append({"move": m.name, "want": want, "why": "two posted records want this number"})
    elif m.state != "posted" and (posted_rivals or holders.get((m.journal_id.id, want))):
        report["skipped_names"].append({"move": m.name, "want": want, "why": "cancelled copy; the posted record has it"})
    elif holder and holder != m.id and holder not in targets:
        report["skipped_names"].append({"move": m.name, "want": want, "why": f"number held by move {holder}"})
    else:
        rename[m.id] = want
while True:   # a bound holder that is not moving (its own rename was skipped) still blocks the number
    blocked = [i for i in rename if holders.get((Move.browse(i).journal_id.id, rename[i]), i) not in rename
               and holders.get((Move.browse(i).journal_id.id, rename[i])) != i]
    if not blocked:
        break
    for i in blocked:
        report["skipped_names"].append({"move": Move.browse(i).name, "want": rename.pop(i),
                                        "why": "number held by a record that keeps its own number"})
cr.execute("select count(*) from account_move where id = any(%s) and inalterable_hash is not null", [list(rename)])
hashed = cr.fetchone()[0]
assert not hashed, f"{hashed} hashed moves in the rename set"
before = {m.id: m.name for m in moves if m.id in rename}
ids = list(rename)
cr.execute("update account_move set name = '~' || id || '~' || name where id = any(%s)", [ids])
cr.execute("""update account_move m set name = t.name from unnest(%s::int[], %s::text[]) t(id, name)
              where m.id = t.id""", [ids, [rename[i] for i in ids]])
cr.execute("update account_move_line l set move_name = m.name from account_move m where m.id = l.move_id and m.id = any(%s)", [ids])
cr.execute("update account_payment p set name = m.name from account_move m where m.id = p.move_id and m.id = any(%s)", [ids])
env.invalidate_all()  # noqa: F821
Move.browse(ids)._compute_split_sequence()
env.flush_all()  # noqa: F821
out("renumbered", len(ids), "skipped", len(report["skipped_names"]))

# 3. exception names ------------------------------------------------------------------------------------------
cr.execute("""update intercompany_exception e set name = regexp_replace(e.name, 'payment .*$', 'payment ' || p.name)
              from account_payment p where p.id = e.payment_id and e.name like '%%payment %%'""")
out("exceptions renamed", cr.rowcount)

# checks ------------------------------------------------------------------------------------------------------
tb_after = trial_balance()
delta = {k: round(tb_after.get(k, 0) - tb_before.get(k, 0), 2) for k in set(tb_before) | set(tb_after)}
delta = {k: v for k, v in delta.items() if abs(v) > 0.005}
per_company = {}
for (c, a), v in delta.items():
    per_company[c] = round(per_company.get(c, 0) + v, 2)
assert all(abs(v) < 0.01 for v in per_company.values()), per_company   # still balanced per company
removed_total = round(sum(r["amount"] for r in report["removed"]), 2)
mismatched = 0
for b in Binding.search([("model", "in", ("account.payment", "account.move"))]):
    s = src.get((b.model, b.pgre_id))
    rec = (Pay if b.model == "account.payment" else Move).browse(b.vps_id).exists()
    move = rec.move_id if b.model == "account.payment" else rec
    if s and move and move.name not in ("/", s["name"]):
        mismatched += 1
report["balance_delta"] = [{"company": c, "account": env["account.account"].with_company(c).browse(a).code, "delta": v}  # noqa: F821
                           for (c, a), v in sorted(delta.items())]
report["renamed"] = [{"was": before[i], "now": rename[i]} for i in ids]
out("removed total", removed_total, "accounts moved", len(delta), "bound records still off-number", mismatched)
os.makedirs(OUT, exist_ok=True)
json.dump(report, open(f"{OUT}/report.json", "w"), indent=1, default=str)
if COMMIT:
    cr.commit()
    out("COMMITTED")
else:
    cr.rollback()
    out("ROLLED BACK (set COMMIT=1 to keep)")
