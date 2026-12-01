"""UBL corporate statements (old-format .xls, no account number in the file): imported into the journal named
here, after 'Allow reconciliation' on its bank GL account (owner decision of 1 Dec 2026, as for the other banks).
Rolls back unless COMMIT=1."""
import os

from odoo import Command

COMMIT = os.environ.get("COMMIT") == "1"
FILES = {f: int(j) for f, j in (pair.split("=") for pair in os.environ.get(
    "FILES", "PRY_UBL_CORP NOV 2026.xls=136;PBR1_UBL_CORP NOV 2026.xls=307").split(";"))}
DIR = os.environ.get("DIR", "/tmp/ubl")
NUMBERS = {307: "200792321"}   # PBR1 UBL, written in the PRY file's transfer to PBR1
su = env(su=True)  # noqa: F821
for fn, jid in FILES.items():
    journal = su["account.journal"].browse(jid)
    if not journal.default_account_id.reconcile:
        journal.default_account_id.reconcile = True
    if jid in NUMBERS and not journal.bank_account_id:
        journal.bank_account_id = su["res.partner.bank"].search([("acc_number", "=", NUMBERS[jid])], limit=1) or \
            su["res.partner.bank"].create({"acc_number": NUMBERS[jid], "partner_id": journal.company_id.partner_id.id})
    att = su["ir.attachment"].create({"name": fn, "raw": open(os.path.join(DIR, fn), "rb").read()})
    wizard = env["account.statement.import"].with_company(journal.company_id).with_context(  # noqa: F821
        allowed_company_ids=[journal.company_id.id]).create({"attachment_ids": [Command.set(att.ids)], "journal_id": jid})
    st = su["account.bank.statement"].search(wizard.action_import()["domain"])
    print("IMPORTED %-28s -> %s %s / %s | %d lines | %.2f -> %.2f | complete=%s | first entry %s" % (
        fn, journal.code, journal.name, journal.company_id.name, len(st.line_ids), st.balance_start,
        st.balance_end_real, st.is_complete, st.line_ids.sorted("date")[:1].move_id.name))
if COMMIT:
    su.cr.commit()
    print("COMMITTED")
else:
    su.cr.rollback()
    print("DRY RUN: rolled back")
