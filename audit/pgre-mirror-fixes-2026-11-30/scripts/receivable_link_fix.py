"""Put the right buyer and contract on receivable documents of companies 1/65/66 where Odoo disagrees with PGRE.

Plan <PGNUM_DIR>/link_plan.json: one row per PGRE-matched document whose Odoo partner is not PGRE's (and not a joint
name containing it) or whose contract sits on a different unit than PGRE's: {id, pgre, partner, prop, fix_partner,
fix_link, pgre_peers}. Proof rule: change a document only when Odoo itself has exactly one contract on PGRE's unit
(or, with no unit, on the documents PGRE matched it to) whose buyer is PGRE's buyer. Partner changes go through
draft -> post with every payment match re-created at the same amount, so no balance moves.
One transaction: rolls back unless COMMIT=1. Writes <PGNUM_OUT>/link_report.json.
"""
import json
import os
import re

COMMIT = os.environ.get("COMMIT") == "1"
# Partner re-bills only with PARTNERS=1: on 17 Oct the owner chose to leave the billed partner as is on these contracts
PARTNERS = os.environ.get("PARTNERS") == "1"
SRC = os.environ.get("PGNUM_DIR", "/mnt/pgnum")
OUT = os.environ.get("PGNUM_OUT", "/mnt/out")
cr = env.cr  # noqa: F821
su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids,  # noqa: F821
                           "tracking_disable": True, "mail_notrack": True, "mail_create_nolog": True})
Move, Line, Partial, Contract = su["account.move"], su["account.move.line"], su["account.partial.reconcile"], su["sale.contract"]
plan = json.load(open(f"{SRC}/link_plan.json"))
rep = {"partner_fixed": [], "link_fixed": [], "skipped": [], "errors": []}


def out(*a):
    print("OUT", *a, flush=True)


def norm(name):
    return re.sub(r"[^a-z]", "", (name or "").lower())


def recv(move):
    return move.line_ids.filtered(lambda l: l.account_id.account_type == "asset_receivable")


def residual(move):
    return round(sum(recv(move).mapped("amount_residual")), 2)


def repartner(move, partner):
    """draft -> new partner -> post, then re-create every match of the document at its old amount."""
    kept = []
    for l in recv(move):
        kept += [("credit", p.debit_move_id, p.amount) for p in l.matched_debit_ids]
        kept += [("debit", p.credit_move_id, p.amount) for p in l.matched_credit_ids]
    acc = recv(move).account_id
    assert len(acc) == 1, f"{move.name}: {len(acc)} receivable accounts"
    pay = move.origin_payment_id
    if pay:
        pay.action_draft()
        pay.write({"partner_id": partner.id, "destination_account_id": acc.id})
        pay.action_post()
    else:
        move.button_draft()
        move.write({"partner_id": partner.id})
        move.line_ids.filtered(lambda l: l.display_type == "payment_term" and l.account_id != acc).write({"account_id": acc.id})
        if move.move_type == "entry":  # migrated receipts are plain entries: the header partner does not reach the lines
            move.line_ids.write({"partner_id": partner.id})
        move.action_post()
    su.flush_all()
    su.invalidate_all()
    assert recv(move).account_id == acc, f"{move.name}: receivable account changed"
    # re-posting a payment can re-match its remembered invoices by itself: only add what is still missing
    want = {}
    for side, other, amount in kept:
        want[(side, other)] = want.get((side, other), 0.0) + amount
    vals = []
    for (side, other), amount in want.items():
        mine = recv(move)
        done = sum(p.amount for p in (mine.matched_debit_ids if side == "credit" else mine.matched_credit_ids)
                   if (p.debit_move_id if side == "credit" else p.credit_move_id) == other)
        need = round(amount - done, 2)
        assert need > -0.02, f"{move.name}: Odoo re-matched {done} with {other.move_id.name}, was {amount}"
        for l in recv(move).filtered(lambda l: l.account_id == other.account_id):
            room = l.amount_residual if side == "debit" else -l.amount_residual
            x = round(min(need, room, abs(other.amount_residual)), 2)
            if x < 0.005:
                continue
            vals.append({"debit_move_id": l.id if side == "debit" else other.id,
                         "credit_move_id": other.id if side == "debit" else l.id,
                         "amount": x, "debit_amount_currency": x, "credit_amount_currency": x})
            need = round(need - x, 2)
            Partial.create(vals[-1])
            su.flush_all()
            su.invalidate_all()
            if need < 0.005:
                break
        assert need < 0.02, f"{move.name}: match with {other.move_id.name} short by {need}"
    assert all(l.partner_id == partner.commercial_partner_id or l.partner_id == partner for l in recv(move)), move.name


touched = Move
for row in plan:
    move = Move.browse(row["id"]).exists()
    if not move or move.state != "posted":
        rep["skipped"].append({"doc": row["pgre"], "why": f"Odoo document {row['id']} {move.state if move else 'gone'}"})
        continue
    want = norm(row["partner"])
    pool = Contract.search([("property_id", "=", row["prop"]), ("state", "!=", "cancel")]) if row["prop"] else Contract
    if not pool:
        pool = Move.browse(row["pgre_peers"]).exists().sold_id
    pool = pool.filtered(lambda c: want in (norm(c.buyer_id.name), norm(c.buyer_id.commercial_partner_id.name)))
    if len(pool) != 1:
        rep["skipped"].append({"doc": move.name, "pgre": row["pgre"], "why": f"{len(pool)} Odoo contracts on PGRE's unit for PGRE's buyer"})
        continue
    contract = pool
    buyer = contract.buyer_id
    try:
        with cr.savepoint():
            before = residual(move)
            if PARTNERS and row["fix_partner"] and move.partner_id.commercial_partner_id != buyer.commercial_partner_id:
                old = move.partner_id.name
                repartner(move, buyer)
                rep["partner_fixed"].append({"doc": move.name, "from": old, "to": buyer.name, "contract": contract.name})
            if move.sold_id != contract and (row["fix_link"] or row["fix_partner"]):
                old = move.sold_id.name
                move.write({"sold_id": contract.id})
                pay = move.origin_payment_id
                if pay and "property_id" in pay._fields and pay.property_id != contract.property_id:
                    pay.write({"property_id": contract.property_id.id, "project_id": contract.property_id.project_id.id})
                rep["link_fixed"].append({"doc": move.name, "from": old, "to": contract.name})
            su.flush_all()
            su.invalidate_all()
            assert abs(residual(move) - before) < 0.01, f"{move.name} residual {residual(move)} != {before}"
            touched |= move
    except Exception as exc:  # noqa: BLE001
        su.invalidate_all()
        rep["errors"].append({"doc": move.name, "error": str(exc).splitlines()[0][:300]})

# full reconciles for lines whose matches were re-created
lines = recv(touched).filtered(lambda l: l.reconciled and not l.full_reconcile_id)
seen, fulls = set(), []
for l in lines:
    if l.id in seen:
        continue
    group, todo = Line, l
    while todo:
        group |= todo
        todo = (todo.matched_debit_ids.debit_move_id | todo.matched_credit_ids.credit_move_id) - group
    seen |= set(group.ids)
    if all(g.reconciled for g in group) and not group.full_reconcile_id:
        fulls.append({"partial_reconcile_ids": [(4, p.id) for p in group.matched_debit_ids | group.matched_credit_ids],
                      "reconciled_line_ids": [(4, g.id) for g in group]})
su["account.full.reconcile"].create(fulls)
su.flush_all()
cr.execute("""select count(*) from account_move m where m.move_type='out_invoice' and m.state='posted' and m.company_id in (1,65,66)
              and ((m.payment_state in ('paid','in_payment') and abs(m.amount_residual) > 0.01)
                or (m.payment_state = 'not_paid' and abs(m.amount_residual - m.amount_total) > 0.01))""")
rep["inconsistent_payment_states"] = cr.fetchone()[0]
out("partner fixed", len(rep["partner_fixed"]), "| contract link fixed", len(rep["link_fixed"]),
    "| skipped", len(rep["skipped"]), "| errors", len(rep["errors"]), "| inconsistent payment states", rep["inconsistent_payment_states"])
for e in rep["errors"][:8]:
    out("ERR", e)
os.makedirs(OUT, exist_ok=True)
json.dump(rep, open(f"{OUT}/link_report.json", "w"), indent=1, default=str)
if COMMIT and not rep["errors"]:
    cr.commit()
    out("COMMITTED")
else:
    cr.rollback()
    out("ROLLED BACK")
