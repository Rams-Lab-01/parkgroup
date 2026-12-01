"""Bank statement setup on sgc_mt_parkgroup (owner, 1 Dec 2026), then import of the November statements.

1. 'Allow reconciliation' on the bank GL accounts whose receipts post straight to the bank account, so a statement
   line can be matched to the entry already booked (else the bank GL counts it twice).
2. Journal 'RAK Bank Retention - PBR1' (BNK14) in PARK REAL ESTATE DEVELOPMENT LLC OPC (65), the holder of the
   account; same name and code as its empty twin in company 1 and as PGRE.
3. Account number on each journal's bank account, so an uploaded file finds its journal by itself.
4. The shipped Mashreq map is noupdate: its unique id and balance column are brought in line.
5. Import of the files in STMT_DIR (skipped when it is empty). Rolls back unless COMMIT=1.
"""
import os

from odoo import Command
from odoo.exceptions import UserError

COMMIT = os.environ.get("COMMIT") == "1"
STMT_DIR = os.environ.get("STMT_DIR", "/tmp/stmts")
su = env(su=True)  # noqa: F821
Journal, Bank = su["account.journal"], su["res.partner.bank"]

# 2. retention journal
pred = su["res.company"].browse(65)
assert pred.name == "PARK REAL ESTATE DEVELOPMENT LLC OPC", pred.name
retention = Journal.search([("company_id", "=", 65), ("name", "=", "RAK Bank Retention - PBR1")])
if not retention:
    retention = Journal.with_company(65).create({"name": "RAK Bank Retention - PBR1", "code": "BNK14",
                                                 "type": "bank", "company_id": 65})
print("retention journal", retention.id, retention.code, retention.default_account_id.code, retention.default_account_id.name)

LINKS = {"019120193753": 225, "019120193327": 516, "019500000682": 376, "0333346067001": 310,
         "0333346067002": retention.id}
for acc, jid in LINKS.items():
    journal = Journal.browse(jid)
    # 1. reconcilable bank account
    if not journal.default_account_id.reconcile:
        journal.default_account_id.reconcile = True
    # 3. account number
    bank = Bank.search([("acc_number", "=", acc)], limit=1) or Bank.create(
        {"acc_number": acc, "partner_id": journal.company_id.partner_id.id})
    if journal.bank_account_id != bank:
        journal.bank_account_id = bank
    print("link %-14s -> %s %s / %s | GL %s reconcile=%s" % (acc, journal.id, journal.name, journal.company_id.name,
                                                             journal.default_account_id.name, journal.default_account_id.reconcile))

# 4. map
su.ref("om_account_bank_statement_import.statement_import_map_mashreq_neo").write(
    {"column_unique_id": "Transaction Reference+Balance", "column_balance": "Balance"})

# 5. import
files = sorted(os.listdir(STMT_DIR)) if os.path.isdir(STMT_DIR) else []
user = env.user.with_context(allowed_company_ids=[58, 65, 66])  # noqa: F821
for fn in files:
    att = su["ir.attachment"].create({"name": fn, "raw": open(os.path.join(STMT_DIR, fn), "rb").read()})
    wizard = env["account.statement.import"].with_context(allowed_company_ids=[58, 65, 66]).create(  # noqa: F821
        {"attachment_ids": [Command.set(att.ids)]})
    try:
        with su.cr.savepoint():
            st = su["account.bank.statement"].search(wizard.action_import()["domain"])
        print("IMPORTED %-40s -> %s %s | %d lines | %.2f -> %.2f | complete=%s" % (
            fn, st.journal_id.code, st.journal_id.name, len(st.line_ids), st.balance_start, st.balance_end_real,
            st.is_complete))
    except UserError as exc:
        print("NOT IMPORTED %-36s: %s" % (fn, str(exc).splitlines()[0]))

if COMMIT:
    su.cr.commit()
    print("COMMITTED")
else:
    su.cr.rollback()
    print("DRY RUN: rolled back")
