# PDC management end to end (28 Nov 2026)

Owner request: extend `sgc_pdc_management` so the cheque register is complete, visible to accounting users and end to end. Done on an isolated copy only. **Production is untouched.**

## What the module does now (19.0.2.0.0)

| Need | Where |
|---|---|
| Visible to accounting | Top menu **Invoicing/Accounting > Cheques (PDC)**. Invoicing users become PDC Users and accounting Administrators become PDC Managers (`security/pdc_account_groups.xml`). The property app keeps a shortcut. |
| Register | Received and issued cheques with list, kanban (by status, maturity bar), form, calendar, pivot, graph and activity views. Filters: matured, next 7 days, open, no bank journal, mirrored from PGRE. Group by party, unit, bank, journal, batch, company, month. |
| Accounting | Optional PDC holding accounts per company (PDC Settings). Register posts a payment through a "PDC" method into the holding account. Clear moves it to the journal's outstanding account and settles the invoice (a journal with no outstanding account is refused, never booked straight to the bank account). Bounce, return and cancel **reverse** the holding entry on that day and mark the payment rejected; a posted entry is never deleted, so closed periods stay untouched. With no holding account, the full cheque is booked as a payment at clearing (as before). The invoice is never marked paid while the cheque is only in hand: the invoice "Add" button, manual reconciling and the automatic advance matching on new instalment invoices all skip a cheque in hand. |
| Controls | Status and accounting links change only through the cheque buttons, not by editing or RPC. Cheques mirrored from PGRE are read-only; only the import changes them. The instalment wizard re-checks everything on the server (instalment on the contract, still open, dated, no live cheque yet) and creates the batch in the company that bills the instalments (`sgc_legal_entity`), refusing a mix of companies. Cheque numbers run on with no gap. |
| Bulk entry | **Cheques from Instalments** on the contract and on the batch: one cheque per open instalment, numbered on from the first cheque number, dated on the due date, for the open invoice balance or the instalment amount. Batches also allow manual multi-line entry. |
| Deposit | **Deposit Slips**: pick received cheques in hand (or use the list action *Create Deposit Slip*), confirm to mark them deposited, print the slip, and *Mark All Cleared*. |
| Receipts | PDC receipt/voucher per cheque, a cheques acknowledgement per batch, and list actions *Download Receipts (ZIP)* (one PDF per record) and *Email Receipts to Parties* (the party's own email only). The same two actions are on Payments. |
| Cheque printing | **Print Cheque** on issued cheques: cheque-leaf layout (178 x 83 mm) with an A/C Payee crossing and top/left offsets per company to fit each bank's leaf. |
| Monitoring | Daily alerts (unchanged), *Needing Attention*, *Cheque Analysis*, and Cheques smart buttons on the contract, contact, tenancy and rent invoice. |
| PGRE cheques | `scripts/pdc_import.py` mirrors PGRE's register (`dp.pdc.*`) and **posts nothing**: it links the payment and entries the sync already mirrored. It can be re-run (upsert on PGRE id): a mirror later cancelled or put under review in PGRE is deleted, a mirror missing from PGRE is listed for a check by hand, links to another company's payment or entry are dropped, and the day-one alert flags are set on create only. Mirrored cheques are read-only in Odoo. |

## PGRE import result (on the copy)

63 PGRE cheques: **35 imported** (24 cleared, 6 issued and open, 5 draft) in 25 batches, across companies 1, 65, 66 and 68, with no entries or payments created. **14** were cancelled in PGRE and are not imported (fresh DB). **14** go to Finance review instead:
- **7 cheques:** confirmed in PGRE, but their PGRE payment is cancelled (PGRE line ids 3, 4, 5, 7, 9, 10, 59).
- **7 cheques:** the party is not in Odoo (6, one vendor) or exists twice (1).

Only 10 of the PGRE holding entries, 3 clearing entries and 2 payments are mirrored in Odoo, so most imported cheques have no accounting link. That is the sync's gap, not the register's. Evidence: `evidence/pdc_import_and_tests_20261128.txt`.

## Found on the way (not changed)

`sgc_project_costing` (server-only; the repo copy is older) restricts `account.account.is_project_cost_account` to accounting Administrators. Its line compute and analytic guard read it without sudo, so **only Administrators can post any entry or payment** on this database. Accountants hit an access error. The fix is to read the flag with `sudo()` in `account_move_line.py` and `analytic_guard.py`. Owner decision.

## Tests

35/35 green on the copy, none skipped (`tests/test_pdc.py` + `tests/test_pdc_accounting.py`). They cover the holding flow both ways, bounce by reversal (also after a lock date), a cheque in hand never settling an invoice, the edit/mirror lock, no-holding mode, batch, deposit slip, instalment wizard on a real contract (numbering, company, refusals), ZIP, email recipients, cheque leaf, accounting-user access, and reports.

Two code-review rounds on 28 Nov. Round 1 asked for the reversal, the settle-only-on-clear guards, the server-side wizard checks and the import hardening above. Round 2 found three more places where a cheque in hand could be spent:
- the instalment invoice cron's open-advance matcher, which would also have failed the whole daily run on the guard;
- the payment-based bank statement generator (`sgc_payment_statement_reconcile`);
- direct creation of booked or mirrored cheques over RPC.

The round-2 fixes also stop booked amounts from being edited and stop import re-runs from re-arming alerts. All of this is applied, 36/36 tests pass, and the reviewer approved it.

Notes for Finance and deploy:
- The repo's copy of `sgc_offplan_rental_property_management` differs from prod: prod's open-advance matcher is on the instalment, the repo's on the invoice. The PDC module covers both versions.
- A cleared cheque's clearing entry is not a payment, so the payment-based bank statement does not pick it up. Match it to the bank statement line by hand, as with any journal entry.

## Run again

```
python scripts/pdc_fetch.py pgre_pdc.json            # PGRE read-only; copy to /var/lib/odoo/pgre_pdc.json
COMMIT=1 odoo shell -d <db> < scripts/pdc_import.py   # posts nothing; rolls back without COMMIT=1
```
Copy on the server: `/root/pdc_work` (db `pdc_test` in `r1_pg`, `run.sh`).

## Deployed to production (28 Nov 2026, owner OK)

- Backups: `/root/backups/sgc_mt_parkgroup_pre_pdc_20261127T232923Z.dump` (DB) and `/root/backups/addons_pre_pdc_20261127T232940Z.tgz` (both modules' old files).
- `sgc_pdc_management` 19.0.1.0.0 -> **19.0.2.0.0** (files byte-identical to the tested copy).
- `sgc_project_costing` 19.0.3.1.0 -> **19.0.3.1.1**: reads `is_project_cost_account` with `sudo()` in `account_move_line.py`, `analytic_guard.py` and `_is_development_cost_account`. Server-only module; the change is in `scripts/costing_sudo_19.0.3.1.1.patch`.
- Checks: upgrade with no errors, restart OK, login 200. An accounting user who is not an Advisor now posts an entry (proved on prod, rolled back). PDC tests 36/36. Costing tests: 2 fail on the copy with or without the fix (date-dependent days variance, and the rollover cron, which the copy turns off but which is active on prod).
- Not done yet: PDC holding accounts per company (only if Finance wants Odoo-side PDC postings), and the PGRE cheque import (`pdc_fetch` + `pdc_import`) on prod.

## General cheques, 19.0.2.1.0 (28 Nov 2026, deployed to prod, owner OK)

Owner: PDC must not be limited to property buyers and tenants. Big amounts go to brokers, vendors and contractors by cheque.
- **Party Role** (Customer / Vendor-Broker): follows the linked invoice type, otherwise the direction, and can be changed (refund cheque to a buyer, cheque received from a vendor). A role or direction that does not fit the invoice is refused, and so is a change after booking.
- **Book Against** (optional account): books the party side to that account instead of the receivable/payable (deposits, DLD/government fees, loans, advances). It cannot be combined with an invoice or instalment. It refuses bank/cash accounts, the PDC holding accounts and every bank/cash journal's accounts. Owner decision: open to all PDC users; Finance links broker commissions through Invoice / Bill so the bill and its VAT exist.
- The labels now read Received / Issued. The form groups "Settles" separately from "Property (optional)".
- Two review rounds (CHANGES REQUIRED, then APPROVE). 44/44 tests. Prod before the upgrade had 3 cheques, none booked, and the backfilled roles match the old mapping.
- Backups: `/root/backups/sgc_mt_parkgroup_pre_pdc_general_20261128T000015Z.dump`, `/root/backups/addons_pre_pdc_general_20261128T000015Z.tgz`.
- `scripts/pdc_import.py` now takes the role from the bound PGRE payment. The copy in `/root/pdc_work` is older: use this one.

## One cheque, several bills, 19.0.2.2.0, and the PGRE import (28 Nov 2026, live on prod)

- **Further Invoices / Bills** sit beside the main Invoice / Bill. Clearing pays them all, oldest due first. A short cheque leaves the rest open with no write-off, and a cheque above the total leaves the excess as an open credit. The bills must be posted, of the cheque's party, and fit the role and direction (bills and refunds are not mixed). They must also share one currency, one bank account of the party and one receivable/payable account: otherwise Odoo would split them into full payments and ignore the cheque amount, so this is refused, with a second check when the payment is made.
- Two more review rounds (CHANGES REQUIRED, then APPROVE). 49/49 tests.
- **PGRE import on prod** (rehearsed first on a fresh copy of prod: dry run, commit, re-run updates 42 and creates 0): 42 cheques in 25 batches imported, nothing posted (entries 18,968, payments 3,507 and posted 18,204, all unchanged), 0 role mismatches. For Finance review: 7 cheques whose PGRE payment is cancelled (PGRE lines 3, 4, 5, 7, 9, 10, 59) and 4 batches whose party is not in Odoo (PGRE batches 12, 15, 16, 29). Evidence: `evidence/pgre_import_prod_20261128.txt`. The PGRE file was deleted from the server after the run.
- Backups: `/root/backups/sgc_mt_parkgroup_pre_pdc_multibill_20261128T002333Z.dump`, `/root/backups/addons_pre_pdc_multibill_20261128T002333Z.tgz`.
- **Holding accounts: owner decision 28 Nov, wait for the R1 de-branch.** Holding stays off on prod: an Odoo cheque books its payment when it clears, and PGRE's PDC entries come in through the sync. After R1, set each company's PDC Received / PDC Payable (PDC Settings) to its own accounts, named as in PGRE and made reconcilable.
