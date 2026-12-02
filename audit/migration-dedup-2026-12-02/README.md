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
