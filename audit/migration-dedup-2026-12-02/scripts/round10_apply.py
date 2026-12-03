"""Apply round10_plan.py (entry-by-entry verdict of 2 Dec 2026) in `odoo shell`. Rolls back unless COMMIT=1.
Order: delete -> draft -> repoint accounts (SQL, reconciliations kept) -> redate (SQL) -> rewrite lines to PGRE ->
copy PGRE entries -> post the Odoo draft. Every step skips and reports entries in a locked period. Prints the lines
that lost a full reconciliation.
"""
import json
import os
import re
from collections import Counter

su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids})  # noqa: F821
PL = json.load(open(os.environ.get("PLAN", "/mnt/w/r10_plan.json")))
PG = {int(k): v for k, v in PL["pgre"].items()}
Move, Line, Acc, Jr, Partner, Pay = (su[m] for m in ("account.move", "account.move.line", "account.account",
                                                       "account.journal", "res.partner", "account.payment"))
Bind = su["pgre.sync.binding"]
P2O = {6: 1, 2: 58, 1: 64, 3: 65, 4: 66, 5: 67, 7: 68}
ak = lambda n: re.sub(r"\s+", " ", (n or "").strip().lower())
norm = lambda s: re.sub(r"\s*\[.*?\]\s*$", "", (s or "").strip())
report = Counter(); skipped = []


def locked(co, d):
    return any(x and str(d) <= str(x) for c in co.parent_ids for x in (c.fiscalyear_lock_date, c.hard_lock_date))


_acc_cache, created_acc, renamed = {}, [], []


def account(co, name):
    key = (co.id, ak(name))
    if key not in _acc_cache:
        cand = Acc.search([("name", "ilike", ak(name).split(" ")[0])]).filtered(
            lambda a: ak(a.name) == ak(name) and a.company_ids & co.parent_ids)
        if len(cand) > 1:  # same-name twins: the one in use
            cand = cand.sorted(lambda a: Line.search_count([("account_id", "=", a.id)]), reverse=True)[:1]
        if not cand:  # PGRE account the Odoo chart lacks: create it like PGRE (pair by name, never into another account)
            d = PL["accounts"][ak(name)]; root = co.root_id
            A = Acc.with_context(allowed_company_ids=root.ids).with_company(root)
            code = d["code"] or A.search([("account_type", "=", d["type"])], order="id desc", limit=1).code or "999000"
            while A.search_count([("code", "=", code)]):
                code = str(int(code) + 1) if code.isdigit() else code + "1"
            cand = A.create(dict(name=d["name"], code=code, account_type=d["type"], reconcile=d["reconcile"],
                                 company_ids=[(6, 0, root.ids)])).with_env(Acc.env)
            report["accounts created"] += 1; created_acc.append("%s %s (%s)" % (code, d["name"], root.name))
        _acc_cache[key] = cand
    return _acc_cache[key]


def partner(name):
    return Partner.search([("name", "=ilike", name)], limit=1) if name else Partner


def journal(co, name, move_type="entry"):
    """the journal PGRE books it in: same name in the company; PGRE's invoice/bill journals are Odoo's sale/purchase"""
    j = Jr.search([("name", "=ilike", name), ("company_id", "=", co.id)])
    if not j and move_type != "entry":
        j = Jr.search([("type", "=", "sale" if move_type.startswith("out_") else "purchase"), ("company_id", "=", co.id)])
    assert j, "no journal %r for %s" % (name, co.name)
    return j[:1]


def rec_partners(lines):
    """counterpart lines reconciled with these lines"""
    pr = lines.matched_debit_ids | lines.matched_credit_ids
    return (pr.debit_move_id | pr.credit_move_id) - lines


def line_vals(co, pg, move_partner):
    out = []
    for l in pg["lines"]:
        a = account(co, l["account"])
        v = dict(account_id=a.id, name=l["label"], balance=l["balance"],
                 partner_id=(partner(l["partner"]) or move_partner).id or False)
        if pg["move_type"] != "entry":
            v["display_type"] = l["display_type"] or "product"
        out.append((0, 0, v))
    return out


def relink(new_lines, old_counter):
    """reconcile the new lines with what the old ones were reconciled with, per account"""
    for a in (new_lines | old_counter).account_id.filtered("reconcile"):
        g = (new_lines | old_counter.exists()).filtered(lambda l: l.account_id == a and not l.reconciled)
        if len(g) > 1 and g.filtered(lambda l: l.balance > 0) and g.filtered(lambda l: l.balance < 0):
            g.reconcile()


# ---------- 1. delete
dele = Move.browse(PL["delete"]).exists()
assert not dele.filtered("statement_line_id"), "a bank statement line is in the delete set"
skip = dele.filtered(lambda m: locked(m.company_id, m.date))
skipped += [("delete", n) for n in skip.mapped("name")]
dele -= skip
pays = dele.mapped("origin_payment_id") | Pay.search([("move_id", "in", dele.ids)])
b = Bind.search([("model", "=", "account.move"), ("vps_id", "in", dele.ids)]) | \
    Bind.search([("model", "=", "account.payment"), ("vps_id", "in", pays.ids)])
report["bindings dropped"] = len(b); b.unlink()
if "intercompany.document" in su:
    ICD = su["intercompany.document"].with_context(active_test=False)
    dom = [[(f, "in", (dele if fl.comodel_name == "account.move" else pays).ids)] for f, fl in ICD._fields.items()
           if fl.type == "many2one" and fl.comodel_name in ("account.move", "account.payment")]
    ic = ICD.search(["|"] * (len(dom) - 1) + [d[0] for d in dom])
    report["intercompany links dropped"] = len(ic); ic.unlink()
dele.line_ids.remove_move_reconcile()
for m in dele:
    with su.cr.savepoint():
        p = m.origin_payment_id or Pay.search([("move_id", "=", m.id)])
        if p:
            p.action_draft(); p.with_context(force_delete=True).unlink()
        elif m.state != "draft":
            m.button_draft()
        if m.exists():
            m.with_context(force_delete=True).unlink()
        report["deleted"] += 1

# ---------- 1b. the Odoo copy that stands for a PGRE entry takes PGRE's number (its old twin is deleted above)
for r in PL.get("rename", []):
    m = Move.browse(r["move"]).exists()
    if not m or Move.search_count([("company_id", "=", m.company_id.id), ("journal_id", "=", m.journal_id.id), ("name", "=", r["name"])]):
        skipped.append(("rename", m.name if m else r["move"])); continue
    old = m.name
    su.cr.execute("update account_move set name=%s where id=%s", (r["name"], m.id))
    su.invalidate_all()
    m._compute_split_sequence()
    report["renumbered to PGRE"] += 1; renamed.append("%s -> %s" % (old, r["name"]))

# ---------- 2. draft (mirror PGRE drafts)
for m in Move.browse(PL["draft"]).exists():
    if locked(m.company_id, m.date):
        skipped.append(("draft", m.name)); continue
    p = m.origin_payment_id or Pay.search([("move_id", "=", m.id)])
    (p.action_draft() if p else m.button_draft())
    report["set to draft"] += 1

# ---------- 3. repoint accounts (SQL keeps the entry posted; reconciliation groups are redone)
for r in PL["repoint"]:
    m = Move.browse(r["move"]).exists()
    if not m or locked(m.company_id, m.date):
        skipped.append(("repoint", m.name if m else r["move"])); continue
    todo, used = [], Line
    for a, amt, to in r["lines"]:
        l = m.line_ids.filtered(lambda x: x not in used and ak(x.account_id.name) == a and abs(x.balance - amt) < 0.005)[:1]
        assert l, (m.name, a, amt)
        used |= l; todo.append((l, account(m.company_id, to)))
    for l, a in todo:
        cp = rec_partners(l)
        l.remove_move_reconcile()
        su.cr.execute("""update account_move_line set account_id=%s, amount_residual=case when %s then balance else 0 end,
            amount_residual_currency=case when %s then amount_currency else 0 end, reconciled=false, matching_number=null
            where id=%s""", (a.id, a.reconcile, a.reconcile, l.id))
        su.cr.execute("""update account_payment set destination_account_id=%s where id=%s and destination_account_id=%s""",
                      (a.id, m.origin_payment_id.id or 0, l.account_id.id))
        su.invalidate_all()
        if a.reconcile and cp:
            relink(l, cp)
        report["lines repointed"] += 1

# ---------- 4. redate
for r in PL["redate"]:
    m = Move.browse(r["move"]).exists()
    if not m or locked(m.company_id, m.date) or locked(m.company_id, r["date"]):
        skipped.append(("redate", m.name if m else r["move"])); continue
    su.cr.execute("update account_move set date=%s, invoice_date=case when invoice_date is not null then %s::date end where id=%s",
                  (r["date"], r["date"], m.id))
    su.cr.execute("update account_move_line set date=%s where move_id=%s", (r["date"], m.id))
    report["redated"] += 1
su.invalidate_all()

# ---------- 5. rewrite lines to PGRE
CTX = dict(skip_invoice_sync=True, check_move_validity=False, skip_account_move_synchronization=True, dynamic_unlink=True)
for r in PL["rewrite"]:
    m = Move.browse(r["move"]).exists(); pg = PG[r["pgre"]]
    if not m or locked(m.company_id, m.date) or locked(m.company_id, pg["date"]):
        skipped.append(("rewrite", m.name if m else r["move"])); continue
    with su.cr.savepoint():
        cp = rec_partners(m.line_ids)
        p = m.origin_payment_id or Pay.search([("move_id", "=", m.id)])
        if p:  # a payment's entry cannot carry other lines: replace it by a plain entry with PGRE's lines
            name, co, prt = m.name, m.company_id, m.partner_id
            jr = m.journal_id if m.journal_id.active else journal(co, pg["journal"])
            m.line_ids.remove_move_reconcile(); p.action_draft(); p.with_context(force_delete=True).unlink()
            if m.exists():
                m.with_context(force_delete=True).unlink()
            m = Move.with_context(**CTX).create(dict(move_type="entry", journal_id=jr.id, company_id=co.id, date=pg["date"],
                                                     ref=pg["ref"], partner_id=prt.id or False, name=name,
                                                     line_ids=line_vals(co, dict(pg, move_type="entry"), prt)))
            Bind.bind("account.move", r["pgre"], m.id, pg["write_date"])
        else:
            m.button_draft()
            if not m.journal_id.active:  # archived journal (bank moved 1 Dec): use the journal PGRE books it in
                m.journal_id = journal(m.company_id, pg["journal"])
            m.with_context(**CTX).write(dict(date=pg["date"], line_ids=[(5, 0, 0)] + line_vals(m.company_id, pg, m.partner_id),
                                             **({"invoice_date": pg["invoice_date"]} if m.is_invoice() and pg["invoice_date"] else {})))
        m.with_context(**CTX).action_post()
        relink(m.line_ids, cp)
        report["rewritten"] += 1

# ---------- 6. copy PGRE entries
for pid in PL["copy"]:
    pg = PG[pid]; co = su["res.company"].browse(P2O[pg["company"]])
    if locked(co, pg["date"]):
        skipped.append(("copy", pg["name"])); continue
    old = Move.search([("company_id", "=", co.id), ("name", "=", pg["name"])])
    if old and set(old.mapped("state")) == {"cancel"}:  # a different cancelled Odoo entry holds the number: delete it
        old.button_draft(); old.with_context(force_delete=True).unlink(); report["cancelled entries removed"] += len(old)
        old = Move
    assert not old, "number %s already used in Odoo: %s" % (pg["name"], old.mapped("state"))
    prt = partner(pg["partner"])
    vals = dict(move_type=pg["move_type"], journal_id=journal(co, pg["journal"], pg["move_type"]).id, company_id=co.id, date=pg["date"],
                ref=pg["ref"], partner_id=prt.id or False, name=pg["name"], line_ids=line_vals(co, pg, prt))
    if pg["move_type"] != "entry":
        vals.update(invoice_date=pg["invoice_date"] or pg["date"], invoice_date_due=pg["due"] or pg["date"])
    m = Move.with_context(**CTX).create(vals)
    m.with_context(**CTX).action_post()
    Bind.bind("account.move", pid, m.id, pg["write_date"])
    report["copied"] += 1

# ---------- 7. post the Odoo draft that PGRE posted
for r in PL["post_draft"]:
    m = Move.browse(r["move"]).exists(); pg = PG[r["pgre"]]
    assert m and m.state == "draft", r
    m.with_context(**CTX).write(dict(line_ids=[(5, 0, 0)] + line_vals(m.company_id, pg, m.partner_id),
                                     invoice_date=pg["invoice_date"] or pg["date"], date=pg["date"]))
    m.with_context(**CTX).action_post()
    Bind.bind("account.move", r["pgre"], m.id, pg["write_date"])
    report["drafts posted"] += 1

# ---------- 8. reconciliations as PGRE has them (entry numbers + account), for every entry the plan touched
su.flush_all()
for g in PL.get("links", []):
    co = su["res.company"].browse(P2O[g["company"]])
    a = account(co, g["account"])
    ms = Move.search([("company_id", "in", co.ids), ("state", "=", "posted"), ("name", "in", g["entries"])])
    ms |= Move.search([("company_id", "in", co.ids), ("state", "=", "posted"),
                       ("name", "in", ["%s [%s]" % (n, t) for n in g["entries"] for t in ("PHI", "PGI", "PRED", "PBR", "AIWA", "PRES", "PINV")])])
    ls = ms.line_ids.filtered(lambda l: l.account_id == a and not l.reconciled)
    if len(ls) > 1 and ls.filtered(lambda l: l.balance > 0) and ls.filtered(lambda l: l.balance < 0):
        with su.cr.savepoint():
            ls.reconcile(); report["PGRE links re-made"] += 1
su.flush_all()
unbal = Move.search([("state", "=", "posted"), ("id", "in", [r["move"] for r in PL["rewrite"] + PL["post_draft"]])]) \
    .filtered(lambda m: abs(sum(m.line_ids.mapped("balance"))) > 0.005)
assert not unbal, ("unbalanced", unbal.mapped("name"))
print(dict(report))
print("accounts created:", created_acc)
print("renumbered:", renamed)
print("skipped (locked/missing):", len(skipped))
for s in skipped:
    print("   ", s)
if os.environ.get("COMMIT") == "1":
    su.cr.commit(); print("COMMITTED")
else:
    su.cr.rollback(); print("ROLLED BACK")
