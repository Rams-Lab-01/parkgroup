# Migration entries not in PGRE - removal of 2 Dec 2026

Owner request (2 Dec 2026): remove the entries of the 9 Oct 2026 migration that do not exist in the source database
(pgre.odoo.com), proven entry by entry. Done on prod `sgc_mt_parkgroup` 2 Dec 2026 ~00:15 UTC.

## Result

| | before | after |
|---|---|---|
| Posted journal entries | 18,134 | 16,148 (1,986 deleted net) |
| Company/month/account cells where Odoo differs from PGRE (excl. AR/revenue) | 2,160 | 1,088 |
| Total absolute difference (excl. AR/revenue) | 453.9M | 230.8M |
| RAK escrow PBR1 2640 / Mashreq escrow PBR2 2859 at 31 Oct | = PGRE | = PGRE (lines and amount); twin 2244 empty, 2249 keeps 2 held lines 1,442,845 |

**Correction (same night):** 1,996 were deleted; the post-check `recount.py` found 10 that were Odoo's only copy of a
SECOND identical PGRE entry (PGRE has two receipts of the same amount on the same day, e.g. PBNK8/2024/00150 and 00151
of 18,057; the classifier tied the migrated copy to the receipt the sync copy already held). They were restored row for
row from the backup (`scripts/restore.sql`: 10 moves, 20 lines, 26 partials, 2 full reconciles, counterpart residuals;
guards: ids absent, counterparts carry exactly the backup's partials) and re-checked (`scripts/recheck.sql`: residuals
and payment states recomputed independently, 0 differences). Recount over the 1,986 that stay deleted: 0 to restore.
Rule for next time: a duplicate must also pass the count test (Odoo keeps >= PGRE entries of identical shape).

Backup: `/root/LAST_MIG_DEDUP_20261202T001240Z.dump` (full prod, taken just before; same size as the rehearsal copy).
Soft locks extended under the 1 Dec rule (all accounts except AR/revenue agree with PGRE):
58 -> 2024-04-30, 64 -> 2025-01-31, 68 -> 2025-07-31 (backup `/root/LAST_LOCK_DATES_20261202T001605Z.dump`).
Company 64 has one draft entry (id 83736, 50,000, dated 2024-06-26, created 19 Nov) inside its lock; if posted, Odoo
moves it to 1 Feb 2025.

## How an entry qualified (all gates, read-only scripts in `scripts/`)

1. `export.sql` (Odoo) + `pgre_export.py` (PGRE: all 16,663 entries in any state, posted lines, payments).
2. `classify.py`: each of the 10,185 migrated entries (created 8-10 Oct, no sync binding) is matched to its PGRE
   original by legacy number (name without company tag, 'Old Name:', or PGRE's 'Was <number>' / 'Moved from <number>'
   after the MISC -> BR/BP/CR/CP rename) with the same amount and the company of its tag; else by content.
   KEEP 7,556 | DUPLICATE 2,008 | CANCELLED_IN_PGRE 532 | NO_SOURCE 89.
3. `acct_check.py`: lines (account name + amount) must equal the PGRE original's, and for a duplicate also the kept
   (sync-bound) copy's. 2,274 pass.
4. `gate.py` against the month check of prod (`mcc_prod_before.csv`): number-proven duplicates (1,780) are forced -
   Odoo holds the PGRE entry twice; a cancelled-in-PGRE entry (216 of 494) is accepted only if removing it moves no
   company/month/account cell away from PGRE. The 278 that fail are entries PGRE re-booked under other numbers
   (example: PGI MISC/2024/11/0017 etc.: cancelled in PGRE, but PGRE's Nov 2024 cash-AJ total still contains them).
5. Rehearsed three times on an isolated restore of prod (own Postgres container/network, crons and mail off):
   before/after month check, every worsened cell explained (`compare.py`): 49 cells touched only by proven duplicates
   (other errors in the same cell remain visible), 9 not touched (PGRE changed between runs), 8 shared with duplicates.

`apply_dedup.py`: asserts the exact set (posted, no statement line, no payment, outside the lock dates), records
reconciliations, clears the 3 intercompany-document links to deleted invoices (IC/2026/00271, 00280, 00289: PINV
invoices INV/2026/00056/66/75 cancelled in PGRE while PGRE keeps the Park Residency bills 1187(A)/2026/46/52/59 posted -
a PGRE inconsistency for Finance), resets to draft and deletes, then re-matches a duplicate's reconciliation on the kept
copy (19 moved, 21 left open: cancelled entries' matches and copies with no free twin line).

## Evidence (`evidence/`, not for git: refs contain people's names)

- `delete_register.csv` - the 1,996 deleted entries (10 marked RESTORED; `deleted_net.txt` = 1,986), PGRE id/name/state, kept copy, proof per row
- `review_register.csv` - 636 held for a person: 278 re-booked in PGRE, 164 kept copy on other accounts than PGRE,
  102 copy on other accounts than PGRE, 89 no PGRE source (mostly contractor bills/JVs, e.g. AIWA construction contract
  8.85M - likely renumbered or edited in PGRE), 3 single copies whose lines differ
- `classify.csv`, `account_check.csv`, `held_by_gate2.csv`, `delete_ids_final.txt`, `mcc_prod_before.csv`, `mcc_prod_after.csv`, `mcc_prod_final.csv` (after the restore)

## Undo

Restore the entries from the backup dump (pg_restore into a side database, copy the account_move/line rows of the ids in
`delete_ids_final.txt`), or restore the whole database from the dump if nothing else changed since.

## Reaching 95% (2 Dec 2026, ~06:30-06:45 UTC)

Owner goal: "parkgroup db should be recon at least 95%". Measure: `scripts/recon_score.py`. An entry counts as
reconciled when Odoo holds it exactly as PGRE does (same company, date and lines, i.e. account name and amount), as
multisets, so two identical PGRE receipts need two Odoo entries. Checked against a fresh PGRE export after the last step.

| step (all rehearsed on an isolated restore of prod first) | PGRE side | Odoo side | Odoo posted |
|---|---|---|---|
| after the dedup above | 90.5% | 86.0% | 16,148 |
| 1. accounts aligned (`align_accounts.py`: 2 renames, 16 accounts created with PGRE's names) + 690 lines moved to PGRE's account (`reaccount_plan.py` -> `reaccount_sql.py`) | 94.7% | 90.0% | 16,148 |
| 2. 253 surplus copies deleted (`dup2.py`/`surplus.py`/`twins2.py` -> `apply_dedup.py`) | 94.7% | 91.4% | 15,895 |
| 3. 184 reconciled lines (111 entries) moved with their reconciliations (`reaccount_reconciled.py`) | **95.4%** | **92.1%** | 15,895 |

By amount: 93.3% of PGRE's entry value, 87.2% of Odoo's. Per company (share of PGRE entries held exactly):
PHI 99.3, PGI 95.6, PRED 97.1, PBR 97.8, AIWA 94.8, PRES 85.4, PINV 87.9.

Gates:
- **Step 1**: pairs need identity (sync binding, or the same number / PGRE "Was <number>"), not only equal amounts. No
  bank/cash, fee or ambiguous lines. Reconciled lines were left for step 3.
- **Step 2**: count test. Odoo held more identical entries (same company, date, lines) than PGRE. Unbound migrated
  copies went first and the sync-bound copy was kept. 0 had a statement line or payment, 0 were in a locked period, and
  matched entries stayed at 14,531. The month check shows 33 cells "worse" by exactly the deleted copy's amount. These
  are cells already wrong for other reasons; for example, PGI Nov 2024 cash in hand is +1.29M before. Example of a
  deleted copy: MISC/2024/11/0037 [PGI], whose PGRE original is CP/2024/11/0019.
- **Step 3**: closed groups only. Every partial of a moved line is with another line moving to the same account; 88
  entries with outside counterparts were left. After the run there was 0 reconciliation lost and 0 cross-account
  partials; residuals equal balance minus partials, with expense lines at 0. The 58 commission bills involved are still
  paid.

Backups: `/root/LAST_REACCOUNT_20261202T062824Z.dump` (before step 1), `/root/LAST_SURPLUS_DEDUP_20261202T063837Z.dump`
(before 2), `/root/LAST_REACCOUNT_REC_20261202T064229Z.dump` (before 3). The soft locks are unchanged; no step touched a
locked period.

Evidence (not for git): `reaccount_plan_applied.csv`, `reaccount_reconciled_applied.csv`, `surplus_deleted_ids.txt`,
`surplus_twins.csv`, `acct_changes.json`, `unmatched_after_95.csv` (what is left, per side).

What is left (1,253 Odoo entries not in PGRE, 699 PGRE entries not in Odoo):
- about 215 Odoo-native installment invoices. These stay under the owner rule: invoicing follows Odoo's schedule.
- 88 reconciled entries whose match runs outside the plan.
- about 90 lines where the account name is not unique (twin accounts).
- 48 with no such account in the Odoo company.
- 97 entries on bank/cash lines.
- 70 with the same amounts but no shared identity.
- PRES/PINV sync-bound entries whose PGRE twin was edited after the sync (account, date or amount).

## Deeper rounds (2 Dec 2026, ~07:15-08:00 UTC): 95.4% -> 97.8%

Each round was rehearsed on a fresh isolated restore of prod, with a full prod backup taken just before
(`/root/LAST_RECON_ROUND2_*`, `_ROUND3_*`, `_OUTSTANDING_*`, `_EXTRA_*`, `_CANCELLED_*`, `_ROUND5_*`, `_LOCKFIX_*`).
Scores are measured against a fresh PGRE export (`pgre_export.py`).

| round | what | PGRE side | Odoo side |
|---|---|---|---|
| start | after the morning work above | 95.4% | 92.1% |
| 2 | 61 closed-group re-accounts; 153 PGRE records replayed through the sync's own applier (`replay.py`: 68 created, 14 updated, rest skipped by the applier's own guards) | 96.3% | 92.5% |
| 3 | `round3.py`: 23 stale migrated copies that PGRE edited after 9 Oct replaced by fresh copies (6 reconciliations re-made); 15 drifted bound copies re-applied (source wins); PGRE journal **Noqoodi** (BNK17, account Noqodi Wallet- IC3) created in PARK RESIDENCY so its 8 parked payments came in | 96.4% | 92.5% |
| 3b | `rebind_accounts.py`: 10 sync account bindings re-pointed to the Odoo account with PGRE's name (ACT/PRY/PGV commission accounts, Commission Payable PRED/PBR, PDC Payable PINV, Commission Revenue - Others): **root cause of the sync booking commission on the generic accounts**. PRED 'Cash Decca - PBR1' renamed to PGRE's 'Cash Decca - PBR 1'. Then 21 more re-accounts | 96.6% | 92.7% |
| 4 | 117 sync-copied payments parked on Outstanding Receipts/Payments moved to their journal's own bank/cash account, as PGRE books them (`OUTSTANDING_OK`, `journal_guard.sql`). RAK escrow PBR1 at 31 Oct still = PGRE (30,125,371.51) | 97.3% | 93.4% |
| 5 | 71 sync-bound copies dropped where an unbound copy equals PGRE (binding moved to the exact copy: `extra_bound_plan.py` -> `fix_extra_bound.py`); 39 entries PGRE cancelled deleted after the month-cell gate (`gate.py`; 45 held: PGRE re-booked the money elsewhere; month check after: 0 touched cells worse); 74 re-accounts incl. unique content pairs (`UNIQUE_CONTENT`) | 97.8% | 94.5% |
| 6 | lock fix + 4 stale 2023/24 copies (below) | **97.8%** | **94.6%** |

By amount: 97.6% of PGRE, 92.8% of Odoo. Excluding customer invoices (PGRE bills installments in advance; Odoo raises
its own, owner 13 Nov; `SCOPE=mirror`): 98.3% of PGRE. Per company (PGRE side): PHI 99.4, PGI 98.8, PRED 98.5,
PBR 99.4, AIWA 97.4, PRES 91.6 (96.4 excl. customer invoices), PINV 94.0.

**Lock dates and branches.** Companies 64-68 are branches of 58, and Odoo applies a parent's lock to its branches. The
58 lock set this morning (30 Apr 2024) therefore also froze months of PRED (from Jul 2023) and PBR (from Nov 2023)
that did not agree with PGRE. 58 was lowered, the 4 stale copies that lock had blocked were refreshed (PRED is now clean
through May 2024), and the locks were re-set so that a parent's lock never passes its branches' clean month.
Effective locks now: 1: 2025-05-31; 58: 2023-10-31; 64: 2025-01-31; 65: 2024-05-31; 66: 2023-10-31; 67: 2024-11-30;
68: 2025-07-31.

What blocks the next month per company (`evidence/mcc_round6.csv`):

| company | next month | blocker |
|---|---|---|
| PRES | Jun 2025 | MISC/2025/06/0001 [PRES]: 117,303 of expenses paid by PGI, in Odoo only |
| PGI | Aug 2024 | CP/2024/08/0011: 404,705 on 'Cash - Aj', while PGRE uses 'Cash- AJ'. Odoo has twin cash accounts, so this needs a Finance choice. |
| PHI | Feb 2025 | INV/2025/00001-2: VAT output 8,683.55 on commission invoices not in Odoo |
| PBR | Nov 2023 | BILL/2023/11/0001: Al Gafry 106,413.30, paid in Odoo. PGRE has no such bill under any number or state. |
| AIWA | Dec 2024 | PCSH1/2024/00001: payment of 2,300. PGRE cancelled it; it is still on the sync hold list. |
| PINV | Aug 2025 | PCSH1/2025/00064: 10,000. Odoo's payment is on Payables, while PGRE posts ACT External Commission Payable against cash. |

Left as it is, and why:
- About 274 Odoo-native customer invoices (by design).
- 47 PINV commission entries whose matches run to migrated bank payments with no PGRE identity.
- 45 cancelled-in-PGRE entries held by the gate.
- 35 bound payments with an exact unbound twin (payments are not dropped automatically).
- 31 lines whose account name is not unique (cash twins).
- 6 payments of PGRE-cancelled entries.
- 2 Odoo fee invoices with no number link.

Evidence (not for git): `unmatched_after_round6.csv`, `cancelled_in_pgre_held_by_gate.csv`,
`cancelled_in_pgre_deleted_ids.txt`, `extra_bound_dropped.csv`, `account_rebind.json`, `round3_stale_force_pays.json`,
`replay_ids.json`, `mcc_r4_before/after.csv`, `mcc_round6.csv`.

## Drift sources fixed (owner decisions, 2 Dec 2026 ~08:02 UTC, LIVE prod)

Backup: `/root/LAST_DRIFT_FIX_20261202T080157Z.dump`. The previous module file is saved at
`/root/LAST_DRIFT_FIX_sale_contract_installment_*.py`. Both changes were rehearsed on an isolated restore before going live.

1. **Payments post straight to the bank/cash account, as PGRE does** (`direct_payment_accounts.py`). 59 payment-method
   lines on 29 bank/cash journals now use the journal's own account instead of Outstanding Receipts/Payments; the
   other 200 journals already did. Rehearsal: a test payment in each of the 29 posted to its journal account.
   om_account_reconcile 1.0.5 moves such a line to Outstanding when a bank statement line is matched to it.
2. **Installment invoices use the account PGRE uses, set per company.** System parameter
   `sgc_property.installment_account.<company id>` = account id is read by `sale.contract.installment._generate_invoices`.
   Set: PRES (1) -> Unearned Income (1041) and PBR (66) -> Unearned Revenue (2157). PRED (65) is not set and keeps Sales
   Account, because PGRE itself moved PRED to Sales Account for most invoices since about mid-2026; Finance decides
   that one. Fees are a separate model and stay on Sales Account (owner rule, 8 Nov). Rehearsal: a PRES installment
   booked on Unearned Income, a PRED one on the product account.
3. Sync account bindings were re-pointed by name (round 3b above). The sync crons stay off; they were off before today.

## Round 7 (2 Dec 2026, ~11:45 UTC, LIVE prod): 97.8% -> 98.1%

Source: PGRE's own bank-recon work (`reports/PGD-Reconciliation-Correction-Register-LIVE-19Nov2026-TEAM-v4.xlsx`,
`PGD-Reconciliation-Cancel-Recheck-19Nov2026.xlsx`, `JV-Still-In-Journal-Voucher-31Oct-Recon-19Nov2026.xlsx`,
`PGD-Bank-Reconciliation-31Oct2026.xlsx`) cross-checked against the unmatched entries. 137 of the 330 PGRE-only entries
have an Odoo twin that differs only by account name.
- `round7_plan.py` (read-only, EXT=1) -> `round7_apply.py`. Backup `/root/LAST_RECON_ROUND7_20261202T114219Z.dump`.
- CASH-AJ: PGRE's replacement entries sat on 'Cash - Aj' while PGRE uses 'Cash- AJ' (by name; of the two same-named
  Odoo accounts the one in use). 11 lines moved (PGI 8, PRED 3) and 7 PGI entries PGRE cancelled deleted. PGI and PRED
  Cash- AJ now equal PGRE in every month (PGI 257,800.30 at 31 Oct).
- PINV: 15 groups moved to the ACT commission accounts with every line they are matched to; 6 PGRE-cancelled MISC
  entries inside those groups deleted. 6 bills became open, as they are in PGRE (5 not paid, 1 partial; 0.23 rounding).
- Clone and prod gave the same result: 92 company/month/account cells closer to PGRE, 0 further. Bank accounts not touched.
- PGI's lock cannot move yet: its branches (PBR at Nov 2023) still cap it.
- Next target: PINV 'PGI Mashreq Bank' is 1,132,591.90 off PGRE (= bank, 79,401.20) at 31 Oct: 20 Odoo-only entries
  (mostly PGRE-cancelled MISC commission payments, net -1,609,315.48) vs 8 PGRE-only payments (net -476,723.58).

## Round 8 (2 Dec 2026, ~11:55 UTC, LIVE prod): 98.1% -> 98.2%, PINV bank = bank

Anchor: `Downloads/PGD-31Oct2026-Reconciliation-VALIDATED-PROOF (1).xlsx` and `reports/PGD-Bank-Reconciliation-31Oct2026`
(PGRE = bank on all 13 accounts at 31 Oct). PINV 'PGI Mashreq Bank' in Odoo was 1,132,591.90 off. That is exactly
the sum of 11 commission payments Odoo still held: 10 cancelled in PGRE and 1 (MISC/2026/02/0009) not in PGRE at all.
- `EXT=1 CASHAJ=0 FORCE_DEL=<11 ids> round7_plan.py` -> `round8_plan.json` -> `round7_apply.py`. Backup
  `/root/LAST_RECON_ROUND8_20261202T115210Z.dump`. Clone and prod gave the same result.
- 11 entries deleted; their bills moved to the ACT commission accounts in 18 groups (43 lines). 19 bills became
  open, as in PGRE (21 not paid, 2 partial).
- PINV PGI Mashreq Bank at 31 Oct = 79,401.20 = PGRE = bank. 44 account-months moved closer to PGRE. One moved
  further: Jul 2026 'External Commission Payable' (non-ACT, PGRE does not use it), by 54,800.30, which is
  BILL/2026/02/0017 left open as it is in PGRE.
- PGRE's 8 PGRE-only payments on that bank were not replayed. They net against Odoo copies with other dates or
  accounts (e.g. PBNK8/2026/00020 dated May in Odoo, Oct in PGRE; the PGRE USD account is missing in PINV), and the
  31-Oct bank total already agrees.
- `reports/PGD-Reconciliation-Correction-Register-LIVE-19Nov2026-TEAM-v4.xlsx` disappeared from `reports/` during
  this round (not moved by this work); the cross-reference falls back to v3.

## Round 9 (2 Dec 2026, ~12:10 UTC, LIVE prod): owner rule "not in PGRE or cancelled in PGRE = delete"

Owner, 2 Dec: whatever PGRE does not have now must be removed (it was probably deleted in PGRE), and whatever PGRE
cancelled must be deleted. Fresh PGRE read (`pgre_export.py`) and Odoo export; every Odoo entry without an exact PGRE
copy (780) classified (`evidence/round9_not_matched_classified.csv`).
- Deleted 76 (`delete_not_in_pgre.py`, sets in `evidence/round9_delete_sets.json`; backup
  `/root/LAST_RECON_ROUND9_DELETE_20261202T120902Z.dump`; clone first, same result):
  39 cancelled in PGRE (same number and company, or bound to a cancelled PGRE payment) and 37 not in PGRE under any
  number, binding or identical content. Included the 4 intercompany-module postings TA/... (41,626.72, the wrong agency
  posts of 27 Nov) with their 4 link records; 9 sync bindings dropped.
- Not deleted, because PGRE does have them: 46 payments bound to a live PGRE payment, 16 entries PGRE holds under
  another number (e.g. PINV PBNK1/2026/00005-6 = PGRE 00003-4, deleting them would break bank = bank), 288 entries
  PGRE holds with different content; 1 AIWA payment PCSH2/2026/00002 (250,000) is a draft in PGRE.
- Not deleted by earlier owner rules (asked again): 120 Odoo installment/fee invoices, 231 bank statement lines
  (Nov statements imported 1 Dec).
- Result: Odoo side 95.1% -> 95.5% (PGRE side 98.2% unchanged); 189 company/month/account cells closer to PGRE,
  12 further (mostly from PGRE-cancelled entries whose money PGRE re-booked elsewhere).
- Owner answers after round 9: keep the 120 Odoo installment/fee invoices (13 Nov rule) and the 231 November bank
  statement lines; AIWA PCSH2/2026/00002 (250,000) set to draft in Odoo, as it is in PGRE (done, prod).

## Round 10 (2 Dec 2026, ~19:00 UTC, LIVE prod): entry-by-entry verdict on every unreconciled item

Owner asked for every unreconciled item with remarks, then for each to be judged against all references
(correction register v3, cancel recheck, JV-still-in-JV, 31-Oct bank recon, 19-Nov statement match log, Nov
reconciling items, the user's VALIDATED-PROOF xlsx). Scripts: `unreconciled_list.py` -> `unreconciled_verdict.py`
-> `round10_plan.py` (read-only) -> `round10_apply.py` (Odoo shell, rolls back unless COMMIT=1).
Workbooks (not for git, customer names): `reports/PGD-Odoo-vs-PGRE-Unreconciled-Items-02Dec2026.xlsx`,
`reports/PGD-Odoo-vs-PGRE-Unreconciled-Verdict-02Dec2026.xlsx` (802 rows: 330 judged, 472 settled by earlier rules).
- Owner answers: INV/2026/00081 (PINV) delete Odoo's 123,602.79, copy PGRE's 28,462.50; rehearse then apply.
- Rehearsed on an isolated clone, then applied; prod output identical to the clone. Backup
  `/root/LAST_RECON_ROUND10_20261202T185646Z.dump`. Clone container/network removed.
- Applied: 137 deleted (87 sync bindings, 2 intercompany links dropped), 3 renumbered to PGRE's number
  (PINV PBNK1/2026/00005->00003, 00006->00004, PBNK12/2026/00098->00085; 00099 skipped, 00084 already taken),
  14 set to draft, 119 lines moved to PGRE's account, 7 redated, 17 rewritten to PGRE's lines, 5 copied from PGRE
  (2 cancelled holders of the same number removed first), 1 draft posted, 19 PGRE reconciliations re-made.
  3 PGI accounts created as in PGRE: 700011 Service Charge, 110028 PGI Mashreq Bank - USD, 220025 Deca - Investor.
- Result (prod, measured after commit): PGRE side 98.2% -> 98.8% (99.6% by amount), Odoo side 95.5% -> 97.0%
  (98.7% by amount). PGI and AIWA 100%; PRES 93.4% is the lowest (Odoo-schedule installment invoices).
  All 13 bank accounts in the validated proof = PGRE at 31 Oct (`bank_cutoff.py`; 3 differed before).
  No unbalanced posted entries. Bills match PGRE payment state (BILL/2026/02/0018 partial 120,000).
- Not copied, for Finance: PGRE PCSH7/2024/00010 looks like a duplicate inside PGRE itself.

## JV -> voucher journals, as PGRE (2 Dec 2026, ~21:35 UTC, LIVE prod)

PGRE's 19-Nov move (`audit/jv-journal-move-2026-11-19`, 1,885 entries from Journal Voucher to BP/BR/CP/CR/IntBK)
was checked against Odoo: 1,845 already sat in the voucher journal with PGRE's number. The still-in-JV list
(`reports/JV-Still-In-Journal-Voucher-31Oct-Recon-19Nov2026.xlsx`, 334): 318 since cancelled in PGRE and already gone
from Odoo, 12 later moved in PGRE, 4 still in JV in both. 178 Odoo entries were still in JV while PGRE holds the
identical entry (same company, date, accounts, amounts) in a voucher journal; `jv_move_apply.py` moved them into the
journal with PGRE's code under PGRE's number (CP 92, CR 32, BP 32, BR 18, IntBK 4). PGI had no Inter Bank/cash journal:
created as code IntBK, general type (PGRE has it as cash type on account Cash; general creates no accounts).
Rehearsed on the clone first (same output). Backup `/root/LAST_JV_TO_VOUCHER_20261202T213415Z.dump`.
After: 0 Odoo entries in JV whose PGRE twin is elsewhere; Odoo JV 1,770 vs PGRE 1,773; score unchanged (98.8% / 97.0%,
content was already equal); all 13 banks = PGRE at 31 Oct.
- Information copied from PGRE onto the same 178 (`jv_info_apply.py`, 2 Dec ~23:10 UTC, LIVE prod; backup
  `/root/LAST_JV_INFO_20261202T231025Z.dump`; dry run first): 178 references (Odoo had the migration tag
  "[PGI] ..."), 450 line labels (Odoo had "/"), 2 missing line partners. 18 partner
  differences kept: the same contact under the tidied Odoo name (18 Oct contact clean-up).
  After: number, date, journal, reference, accounts, amounts and labels equal PGRE on all 178.

## PRY admin fee: standard price less a discount line (3 Dec 2026, ~23:38 UTC 2 Dec, LIVE prod)

Owner, 3 Dec: a fee below the standard price keeps the standard price and shows the reduction as a discount.
`admin_fee_discount_apply.py` (rehearsed on the clone, identical; backup
`/root/LAST_ADMIN_FEE_DISCOUNT_20261202T233745Z.dump`) changed the 39 PRY admin-fee invoices below 5,250. Each now has
Admin Fee 5,000 + 5% VAT plus "Admin Fee discount (x% of the standard 5,250)" on the new account 500030 Admin Fee
Discount, and its total equals the agreed amount: 7 go from 5,250 to PGRE's 3,000, and 32 keep their 3,000/3,500/3,675
total. Payment states are unchanged and payments were re-matched. Receivable -15,750; Admin Fee Discount 72,452.50
across 39 invoices. INV/2026/00989 had 0% VAT and now carries VAT inside the same 3,500 (PGRE has no VAT): owner to confirm.
`recon_score.py` / `unreconciled_list.py` net the discount line into the admin fee (`onet`). Score: 98.8% PGRE side,
97.1% Odoo side.
