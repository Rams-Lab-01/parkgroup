"""Point installment lines that still sit on a cancelled invoice at the owner company's posted invoice for the same
installment (same contract unit, amount, buyer and 'Installment N' ref, not on any other line), so the daily
generator does not raise a duplicate. Rolls back unless COMMIT=1.
"""
import os

COMMIT = os.environ.get("COMMIT") == "1"
su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids,  # noqa: F821
                           "tracking_disable": True, "mail_notrack": True})
cr = env.cr  # noqa: F821
cr.execute("""
    select l.id, t.id, (tp.id = b.id or tp.commercial_partner_id = b.commercial_partner_id)
    from sale_contract_installment l join sale_contract c on c.id = l.contract_id
    join account_move ci on ci.id = l.invoice_id and ci.state = 'cancel'
    join res_partner b on b.id = c.buyer_id
    join account_move t on t.company_id = c.company_id and t.move_type = 'out_invoice' and t.state = 'posted'
         and abs(t.amount_total - l.amount) < 0.01 and t.ref ilike '%%- ' || l.name
         and not exists (select 1 from sale_contract_installment x where x.invoice_id = t.id)
         and (t.sold_id = c.id or t.property_id = c.property_id)
    join res_partner tp on tp.id = t.partner_id""")
rows = cr.fetchall()
lines = [r[0] for r in rows]
ok = len(lines) == len(set(lines)) and len({r[1] for r in rows}) == len(rows) and all(r[2] for r in rows)
Line, Move = su["sale.contract.installment"], su["account.move"]
for lid, tid, _same in rows:
    line, twin = Line.browse(lid), Move.browse(tid)
    old = line.invoice_id.name
    line.invoice_id = twin
    if not twin.sold_id:
        twin.sold_id = line.contract_id
    print("OUT", line.contract_id.name, line.name, old, "->", twin.name, twin.payment_state, flush=True)
su.flush_all()
if COMMIT and ok:
    cr.commit()
    print("OUT COMMITTED", len(rows), flush=True)
else:
    cr.rollback()
    print("OUT ROLLED BACK", len(rows), "ok" if ok else "NOT one-to-one / buyer differs", flush=True)
