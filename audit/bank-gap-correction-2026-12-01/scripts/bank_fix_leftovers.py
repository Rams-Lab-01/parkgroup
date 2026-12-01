"""Bank correction, pass 2 (1 Dec 2026): the items bank_fix_vs_pgre.py held, each traced by hand to PGRE and the bank.
Run in `odoo shell`. Rolls back unless COMMIT=1. Each step runs in its own savepoint: a step that fails its checks is
printed as HELD and changes nothing. Every changed record carries a chatter note.

  pgi_merge       Park INV Properties has two journals 'PGI Mashreq Bank' (J440 acct 101034, J441 acct 101035) for the
                  one PGRE journal 101: J441's lines move to J440's account, J441 is archived.
  pgi_statement   the November PGI statement (file 'PARK INV') was imported into Park Group Investment's J225: moved to
                  J440 with the bank account. PGRE: Park INV's account = the statement opening balance (79,401.20).
  to_bank         bound payments dated before the statements whose bank line sits on Outstanding (PGRE: on the bank).
  to_cash         PCSH11/2026/00067 28,500: a Cash Decca receipt booked on the RAK escrow account (PGRE: cash).
  cancel_pgre     MISC/2026/05/0014 [PRES]: unbound migration copy of an entry PGRE cancelled.
  extra_j136/310 unbound migration receipts PGRE does not have (one more receipt than PGRE on that day), cancelled;
                  the invoices they paid are matched the way PGRE matches them.
  copy_pgre       PGRE records Odoo lost: receipt PCSH6/2024/00017 (deleted in Odoo) and the Aiwa PDC batch entries
                  35847/35830 (on the sync hold list; the bank statement shows the 30 Oct clearing).
  allocations     receipts copied from PGRE that pay fewer invoices than in PGRE.
"""
import os

from odoo.addons.sgc_pgre_sync.services import specs
from odoo.addons.sgc_pgre_sync.services.applier import PgreApplier
from odoo.addons.sgc_pgre_sync.services.pgre_remote import PgreRemote

COMMIT = os.environ.get("COMMIT") == "1"
STEPS = os.environ.get("STEPS", "pgi_merge,pgi_statement,bank_methods,to_bank,to_cash,cancel_pgre,extra_j136,extra_j310,copy_pgre,allocations").split(",")
NOTE = "Bank correction of 1 Dec 2026, pass 2 (Odoo against PGRE and the bank statement)"
su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids,  # noqa: F821
                           "tracking_disable": True, "mail_notrack": True, "mail_create_nolog": True})
M, J, AML, Param = su["account.move"], su["account.journal"], su["account.move.line"], su["ir.config_parameter"]
remote = PgreRemote.from_env(su)
remote.authenticate()
applier = PgreApplier(su, remote, dry_run=False)


class Held(Exception):
    pass


def check(cond, why):
    if not cond:
        raise Held(why)


def binding(model, vps_id):
    su.cr.execute("select pgre_id from pgre_sync_binding where model=%s and vps_id=%s", [model, vps_id])
    return [r[0] for r in su.cr.fetchall()]


def repoint(line, account, why):
    old = line.account_id
    line.with_context(skip_account_move_synchronization=True).write({"account_id": account.id})
    pay = line.move_id.origin_payment_id
    if pay and pay.outstanding_account_id == old:
        pay.outstanding_account_id = account
    line.move_id.message_post(body="%s: line %.2f moved from %s to %s (%s)." % (
        NOTE, line.balance, old.display_name, account.display_name, why))


def ar(move):
    return move.line_ids.filtered(lambda l: l.account_id.account_type == "asset_receivable")


def cancel_move(move, why):
    check(move.state == "posted", "%s is %s" % (move.name, move.state))
    for l in move.line_ids.filtered(lambda l: l.matched_debit_ids or l.matched_credit_ids):
        l.remove_move_reconcile()
    move.button_draft()
    move.button_cancel()
    move.message_post(body="%s: cancelled, %s." % (NOTE, why))


def pgre_one(model, pid, fields):
    rows = list(remote.search_read(model, [("id", "=", pid)], fields))
    check(len(rows) == 1, "PGRE %s %s not found" % (model, pid))
    return rows[0]


def pgi_merge():
    j440, j441 = J.browse(440), J.browse(441)
    check(j440.company_id == j441.company_id and j440.company_id.id == 68 and j440.name == j441.name == "PGI Mashreq Bank",
          "J440/J441 are no longer the two Park INV 'PGI Mashreq Bank' journals")
    src, dst = j441.default_account_id, j440.default_account_id
    check(src.name == dst.name, "account names differ")
    lines = AML.search([("account_id", "=", src.id)])
    check(not lines.filtered(lambda l: l.company_id != j441.company_id or l.move_id.statement_line_id),
          "J441's account carries statement lines or other companies' lines")
    for l in lines:
        repoint(l, dst, "J441 duplicates J440 for the same PGRE journal 101")
    su.cr.execute("update pgre_sync_binding set vps_id=440 where model='account.journal' and vps_id=441 returning pgre_id")
    print("    %d lines moved to %s; journal bindings moved to J440: %s" % (len(lines), dst.code, su.cr.fetchall()))
    j441.active = False


def pgi_statement():
    st = su["account.bank.statement"].search([("journal_id", "=", 225), ("name", "ilike", "PARK INV")])
    check(len(st) == 1 and not any(st.line_ids.mapped("is_reconciled")), "no single unreconciled PARK INV statement on J225")
    j225, j440 = J.browse(225), J.browse(440)
    fields = ["date", "payment_ref", "amount", "partner_id", "ref", "narration", "transaction_type", "account_number",
              "partner_name", "unique_import_id", "amount_currency", "foreign_currency_id", "sequence"]
    vals = []
    for row in st.line_ids.read(fields):
        row.pop("id")
        vals.append({k: (v[0] if isinstance(v, tuple) else v) for k, v in row.items()} | {"journal_id": j440.id})
    head = {"name": st.name, "journal_id": j440.id, "balance_start": st.balance_start, "balance_end_real": st.balance_end_real}
    attachments, lines = st.attachment_ids, st.line_ids
    st.unlink()   # Odoo refuses to delete lines of a statement that still exists
    lines.exists().unlink()
    new = su["account.bank.statement"].create(head | {"line_ids": [(0, 0, v) for v in vals]})
    attachments.write({"res_id": new.id})
    check(round(new.balance_end - new.balance_end_real, 2) == 0, "moved statement does not close: %s vs %s" % (new.balance_end, new.balance_end_real))
    ba = j225.bank_account_id
    if ba:
        j225.bank_account_id = False
        ba.write({"partner_id": j440.company_id.partner_id.id} | ({"company_id": j440.company_id.id} if "company_id" in ba._fields and ba.company_id else {}))
        j440.bank_account_id = ba
    print("    statement %s: %d lines on J440, %.2f -> %.2f, bank account %s" % (new.name, len(new.line_ids), new.balance_start, new.balance_end_real, ba.acc_number))


def to_bank():
    for mid, jid, pgre_pay in ((86160, 376, 6224), (73788, 136, 6165)):
        move, journal = M.browse(mid), J.browse(jid)
        pay = move.origin_payment_id
        check(pay and pgre_pay in binding("account.payment", pay.id), "%s is not bound to PGRE payment %s" % (move.name, pgre_pay))
        check(str(move.date) <= "2026-10-31" and pay.journal_id == journal, "%s: date or journal changed" % move.name)
        p = pgre_one("account.payment", pgre_pay, ["state", "amount", "journal_id"])
        check(p["state"] in ("paid", "in_process", "posted") and journal.name.lower() in p["journal_id"][1].lower(),
              "PGRE payment %s: %s on %s" % (pgre_pay, p["state"], p["journal_id"][1]))
        line = move.line_ids.filtered(lambda l: l.account_id == pay.outstanding_account_id and not l.reconciled
                                      and not (l.matched_debit_ids or l.matched_credit_ids))
        check(len(line) == 1 and line.account_id != journal.default_account_id, "%s: no single open Outstanding line" % move.name)
        repoint(line, journal.default_account_id, "PGRE has this payment on the bank on %s; it is in the opening balance of the November statement" % move.date)
        print("    %s %.2f -> %s" % (move.name, line.balance, journal.default_account_id.with_company(journal.company_id).code))


def to_bank_trace():
    """As to_bank, for every ELSEWHERE payment row of a trace CSV ($TRACE, journal $JID) dated up to 31 Oct whose bound
    Odoo copy has the same journal, date and amount but its bank line on Outstanding (copies the sync numbered itself)."""
    import csv
    journal = J.browse(int(os.environ["JID"]))
    bank = journal.default_account_id
    for r in csv.DictReader(open(os.environ["TRACE"])):
        if r["class"] != "ELSEWHERE" or not r["pgre_key"].startswith("account.payment:") or r["date"] > "2026-10-31":
            continue
        pid = int(r["pgre_key"].split(":")[1])
        pay = su["account.payment"].browse(binding_rev("account.payment", pid)).exists()
        p = pgre_one("account.payment", pid, ["state", "amount", "journal_id", "date", "payment_type"])
        sign = 1 if p["payment_type"] == "inbound" else -1
        ok = (len(pay) == 1 and pay.journal_id.name == journal.name and pay.company_id == journal.company_id and str(pay.date) == p["date"] == r["date"] and pay.amount == p["amount"]
              and p["state"] in ("paid", "in_process", "posted") and journal.name.lower() == p["journal_id"][1].lower())
        line = pay.move_id.line_ids.filtered(lambda l: l.account_id == pay.outstanding_account_id != bank and not l.reconciled
                                             and round(l.balance - sign * p["amount"], 2) == 0) if ok else AML
        if len(line) != 1:
            print("    held %s: Odoo copy %s does not match" % (r["pgre_move"][:30], pay.mapped("name")))
            continue
        repoint(line, bank, "PGRE has payment %s on the bank on %s; it is in the opening balance of the November statement"
                % (r["pgre_move"].split(" ")[0], pay.date))
        print("    %s (PGRE %s) %.2f -> %s" % (pay.name, r["pgre_move"].split(" ")[0], line.balance, bank.with_company(journal.company_id).code))


def bank_methods():
    """A journal ($JID, J440 first: methods on 101034; J310: 24 November payments) whose payments post straight to the bank can never meet a statement line and
    the dashboard card counts them twice. Set them to the company's Outstanding accounts like every other bank journal
    and move its November payments (not yet matched) there."""
    j = J.browse(int(os.environ.get("JID", "440")))
    co = j.company_id
    acc = {t: su["account.account"].with_company(co).search([("code", "=", c), ("company_ids", "in", co.id)])
           for t, c in (("inbound", "101003"), ("outbound", "101004"))}
    check(all(len(a) == 1 and a.name.startswith("Outstanding") for a in acc.values()), "Outstanding accounts of %s: %s" % (co.name, acc))
    for m in j.inbound_payment_method_line_ids | j.outbound_payment_method_line_ids:
        if m.payment_account_id == j.default_account_id:
            m.payment_account_id = acc[m.payment_type]
    for pay in su["account.payment"].search([("journal_id", "=", j.id), ("date", ">", "2026-10-31"), ("state", "not in", ("draft", "canceled")),
                                             ("outstanding_account_id", "=", j.default_account_id.id)]):
        line = pay.move_id.line_ids.filtered(lambda l: l.account_id == j.default_account_id and not l.reconciled)
        check(len(line) == 1, "%s: no single bank line" % pay.name)
        repoint(line, acc[pay.payment_type], "November payment: it waits on Outstanding for its statement line")
        print("    %s %s %.2f -> %s" % (pay.name, pay.date, line.balance, acc[pay.payment_type].name))
    print("    methods: %s" % [(m.payment_type, m.name, m.payment_account_id.name) for m in j.inbound_payment_method_line_ids | j.outbound_payment_method_line_ids])


def to_cash():
    move = M.browse(79891)
    pay = move.origin_payment_id
    p = pgre_one("account.payment", 6312, ["state", "amount", "journal_id"])
    check(pay.journal_id.id == 324 and "cash decca" in p["journal_id"][1].lower() and p["amount"] == pay.amount,
          "payment journal %s / PGRE %s" % (pay.journal_id.name, p["journal_id"][1]))
    line = move.line_ids.filtered(lambda l: l.account_id == J.browse(310).default_account_id)
    check(len(line) == 1 and not line.reconciled, "no single open escrow line")
    repoint(line, pay.journal_id.default_account_id, "Cash Decca receipt; PGRE books it on Cash Decca - PBR 1")
    print("    %s %.2f -> %s" % (move.name, line.balance, pay.journal_id.default_account_id.code))


def cancel_pgre():
    move = M.browse(28344)
    check(not binding("account.move", move.id), "bound")
    p = pgre_one("account.move", 23219, ["state", "name"])
    check(p["state"] == "cancel" and move.name.startswith(p["name"]), "PGRE %s is %s" % (p["name"], p["state"]))
    check(not move.line_ids.filtered(lambda l: l.matched_debit_ids or l.matched_credit_ids), "reconciled")
    cancel_move(move, "PGRE cancelled %s; the bound copy carries the same bank lines" % p["name"])
    print("    cancelled %s" % move.name)


def rematch(lines, label):
    lines = lines.filtered(lambda l: not l.reconciled)
    if lines:
        lines.reconcile()
    print("    %s: %s" % (label, ", ".join("%s res %.2f" % (m.name, m.amount_residual) for m in lines.move_id)))


def pgre_inv_res(name, partner):
    rows = list(remote.search_read("account.move", [("name", "=", name), ("partner_id", "=", partner)], ["amount_residual"]))
    return rows[0]["amount_residual"] if len(rows) == 1 else None


def extra_j136():
    # J136: PGRE has 4 monthly 5,486.60 receipts for this buyer (24 Jun, 28 Jul, 8 Sep, 9 Oct); Odoo has an extra 12 Sep.
    move = M.browse(31530)
    check(move.name == "PBNK12/2026/00112" and not binding("account.payment", move.origin_payment_id.id) and not binding("account.move", move.id), "PBNK12/2026/00112 bound")
    inv, oct_rcpt = M.browse(18560), M.browse(69880)
    cancel_move(move, "a receipt PGRE does not have (the buyer's 5,486.60 receipts are 24 Jun, 28 Jul, 8 Sep and 9 Oct)")
    rematch(ar(inv) | ar(oct_rcpt), "J136 INV/2026/00567 [PRES] with PBNK12/2026/00132 as in PGRE")
    want = pgre_inv_res("INV/2026/00567", 345)
    check(want is not None and round(inv.amount_residual - want, 2) == 0, "INV/2026/00567 [PRES] residual %.2f, PGRE %s" % (inv.amount_residual, want))


def extra_j310():
    # J310, buyer 965 (PGRE 935): one extra 9,777.31 receipt on 26 Aug 2025 and on 9 Jul 2026.
    for mid, name in ((60599, "PBNK8A/2025/00260"), (61194, "PBNK8A/2026/00202")):
        m = M.browse(mid)
        check(m.name == name and not binding("account.move", mid), "%s bound or renamed" % name)
        cancel_move(m, "PGRE has one receipt fewer of this amount on %s; the bound receipts are kept" % m.date)
    # INV/2025/01139 was raised by the receipt route for PBNK8/2025/00408; PGRE applies that receipt to INV/2025/00005-6.
    phantom = M.browse(82008)
    check(not binding("account.move", phantom.id), "INV/2025/01139 is bound")
    # Its installment line goes to the migrated invoice of the same installment (as hang_lines_on_twins.py), so the
    # daily generator does not raise it again.
    su.cr.execute("""select l.id, t.id from sale_contract_installment l join sale_contract c on c.id = l.contract_id
        join account_move t on t.company_id = c.company_id and t.move_type = 'out_invoice' and t.state = 'posted'
         and abs(t.amount_total - l.amount) < 0.01 and t.ref ilike '%%%%- ' || l.name and t.id != l.invoice_id
         and not exists (select 1 from sale_contract_installment x where x.invoice_id = t.id)
         and (t.sold_id = c.id or t.property_id = c.property_id)
        where l.invoice_id = %s""", [phantom.id])
    hang = su.cr.fetchall()
    su.cr.execute("select count(*) from sale_contract_installment where invoice_id=%s", [phantom.id])
    n = su.cr.fetchone()[0]
    check(len({h[0] for h in hang}) == len(hang), "INV/2025/01139: ambiguous twins %s" % hang)
    if n > len(hang):   # installment 30 is due 5 Dec 2026: the daily generator raises it again on Odoo's schedule
        print("    %d installment line(s) stay on the cancelled invoice for the generator" % (n - len(hang)))
    for lid, tid in hang:
        line = su["sale.contract.installment"].browse(lid)
        line.invoice_id = M.browse(tid)
        print("    installment line %s (%s) -> %s" % (lid, line.name, line.invoice_id.name))
    cancel_move(phantom, "raised by the receipt route for PBNK8/2025/00408, which PGRE applies to INV/2025/00005 and 00006")
    r408, r411 = M.browse(82007), M.browse(71924)
    for l in ar(r411).filtered(lambda l: l.matched_debit_ids or l.matched_credit_ids):
        l.remove_move_reconcile()
    rematch(ar(r408) | ar(r411) | ar(M.browse(48517)) | ar(M.browse(48518)) | ar(M.browse(48519)), "J310 26 Aug 2025 receipts as in PGRE")
    # PBNK8/2026/00205 pays INV/2026/00908 in PGRE; in Odoo it sat on agency receipt BP/2026/07/0034 (Finance item).
    r205, inv908 = M.browse(82006), M.browse(50213)
    for l in ar(r205):
        l.remove_move_reconcile()
    rematch(ar(r205) | ar(inv908), "J310 PBNK8/2026/00205 on INV/2026/00908 [PRED] as in PGRE")
    check(inv908.amount_residual == 0, "INV/2026/00908 [PRED] still open")


def copy_pgre():
    # Receipt PCSH6/2024/00017 (50,000, 20 Nov 2024, Mashreq escrow PBR2): its Odoo copy was deleted, the binding left.
    su.cr.execute("select id, vps_id from pgre_sync_binding where model='account.payment' and pgre_id=4529")
    rows = su.cr.fetchall()
    check(all(not su["account.payment"].browse(v).exists() for _i, v in rows), "PCSH6/2024/00017 still has an Odoo copy")
    su.cr.execute("delete from pgre_sync_binding where model='account.payment' and pgre_id=4529")
    res = applier.apply_records("account.payment", remote.read("account.payment", [4529], specs.source_fields("account.payment")))
    pay = su["account.payment"].browse([v for v in (binding_rev("account.payment", 4529))]).exists()
    check(res.get("created") == 1 and len(pay) == 1 and pay.state not in ("draft", "canceled"), "PCSH6/2024/00017 not created: %s" % res)
    bank = J.browse(376).default_account_id
    if not pay.move_id.line_ids.filtered(lambda l: l.account_id == bank):
        line = pay.move_id.line_ids.filtered(lambda l: l.account_id == pay.outstanding_account_id)
        repoint(line, bank, "dated before the statements; PGRE has it on the bank")
    print("    created %s %s %.2f on %s, pays %s" % (pay.name, pay.date, pay.amount, pay.journal_id.name,
          ", ".join("%s res %.2f" % (i.name, i.amount_residual) for i in pay.reconciled_invoice_ids)))
    # Aiwa PDC batch 00082: PGRE clears cheque 000441 on 30 Oct (35847) after issuing 000443 (35830).
    held = [i for i in (Param.get_param("pgre_sync.hold.account.move") or "").replace(" ", "").split(",") if i]
    for pid in (35847, 35830):
        check(not binding_rev("account.move", pid), "PGRE move %s already bound" % pid)
    Param.set_param("pgre_sync.hold.account.move", ",".join(i for i in held if i not in ("35847", "35830")))
    res = applier.apply_records("account.move", remote.read("account.move", [35847, 35830], specs.source_fields("account.move")))
    moves = M.browse([v for pid in (35847, 35830) for v in binding_rev("account.move", pid)]).exists()
    check(res.get("created") == 2 and len(moves) == 2 and all(m.state == "posted" for m in moves), "Aiwa entries not created: %s" % res)
    print("    created %s" % ", ".join("%s %s %s" % (m.name, m.date, [(l.account_id.name[:18], l.balance) for l in m.line_ids]) for m in moves))


def binding_rev(model, pgre_id):
    su.cr.execute("select vps_id from pgre_sync_binding where model=%s and pgre_id=%s and vps_id is not null", [model, pgre_id])
    return [r[0] for r in su.cr.fetchall()]


def allocations():
    """Receipts copied from PGRE whose PGRE allocation had more invoices. Odoo invoices on its own schedule, so the
    invoice set may differ by design: only an open (unallocated) credit is a real gap; it is matched to the Odoo
    invoices named like PGRE's, else left open and reported."""
    for name in ("PBNK8/2026/00199", "PCSH6/2026/00333", "PBNK12/2026/00169"):
        pay = su["account.payment"].search([("name", "=", name), ("state", "not in", ("draft", "canceled"))])
        check(len(pay) == 1, "%s: %d Odoo payments" % (name, len(pay)))
        pids = binding("account.payment", pay.id)
        check(len(pids) == 1, "%s: bound to %s" % (name, pids))
        p = pgre_one("account.payment", pids[0], ["name", "reconciled_invoice_ids", "amount"])
        pinv = remote.read("account.move", p["reconciled_invoice_ids"], ["name", "amount_residual"])
        credit = ar(pay.move_id).filtered(lambda l: not l.reconciled)
        if credit:
            todo = M.search([("move_type", "=", "out_invoice"), ("state", "=", "posted"), ("company_id", "=", pay.company_id.id),
                             ("partner_id.commercial_partner_id", "=", pay.partner_id.commercial_partner_id.id), ("amount_residual", "!=", 0),
                             ("name", "in", [i["name"] for i in pinv] + [i["name"] + " [%s]" % t for i in pinv for t in ("PRED", "PRES", "PBR", "PHI")])])
            if todo:
                rematch(credit | ar(todo), "%s on PGRE's invoices" % name)
        print("    %s (PGRE %s): Odoo open credit %.2f, pays %s | PGRE pays %s" % (
            name, p["name"], -sum(ar(pay.move_id).mapped("amount_residual")),
            ", ".join("%s res %.2f" % (i.name, i.amount_residual) for i in pay.reconciled_invoice_ids),
            ", ".join("%s res %.2f" % (i["name"], i["amount_residual"]) for i in pinv)))


for step in STEPS:
    print("== %s" % step)
    try:
        with su.cr.savepoint():
            globals()[step]()
            su.flush_all()
        print("  DONE %s" % step)
    except Held as e:
        print("  HELD %s: %s" % (step, e))
    except Exception as e:   # noqa: BLE001 - report and keep going; the savepoint rolled the step back
        print("  FAILED %s: %r" % (step, e))

if COMMIT:
    su.cr.commit()
    print("COMMITTED")
else:
    su.cr.rollback()
    print("DRY RUN: rolled back")
