# Bank gap correction — 1 Dec 2026

Odoo's bank accounts for the statement journals did not agree with the bank at 31 Oct 2026, the opening balance of the
November statements. PGRE agreed with the bank to within fils. Two passes brought Odoo in line with PGRE and the bank.
Prod DB `sgc_mt_parkgroup`. Backups: `/root/LAST_BANK_FIX_20261201T103041Z.dump` (before pass 1),
`/root/LAST_BANK_CARD_20261201T113357Z.dump` (before the card fix), `/root/LAST_BANK_FIX2_20261201T144240Z.dump`
(before pass 2).

## Result at 31 Oct: Odoo = PGRE on every statement journal

| Journal | Odoo before | Odoo − bank opening now | Note |
|---|---:|---:|---|
| J310 RAK escrow PBR1 | +7,570,949.26 | −0.03 | fils: PGRE's own difference with the bank |
| J376 Mashreq escrow PBR2 | +1,215,416.65 | −0.14 | as above |
| J138 UBL escrow PRY | +5,080,858.11 | −0.20 | as above |
| J307 UBL PBR1 | +2,721,162.94 | 0.00 | |
| J136 UBL corporate PRY | −4,049,480.40 | 0.00 | |
| J299 PH UBL | −1,283,087.70 | 0.00 | |
| J516 Mashreq corporate PBR2 | +282,457.51 | 0.00 | |
| J440 PGI Mashreq (Park INV Properties) | statement was on J225 | 0.00 | statement moved from J225, see pass 2 |
| J576 RAK retention PBR1 | −1,418,694.12 | −0.55 | PGRE keeps it on account 4651 (no same-name journal) |

Every dashboard bank card equals its last statement's closing balance. All 235 November statement lines are open for
the team to match.

## Pass 1 (`bank_fix_vs_pgre.py`, 5 runs, morning)

- **A, duplicates (35 cancelled):** unbound migration copies ([PRES]/[PRED]) of entries Odoo already holds bound to PGRE.
  Where the copy carried the vendor and its bill reconciliation, they were moved to the bound twin first.
- **B, lines on the parent-chart account:** the 9 Oct migration booked bank lines on the parent chart's account of the
  same name (e.g. "UBL Bank - PBR1" id 2241) instead of the journal's own account; moved (names agree, case-insensitive).
  Entries Odoo never had were copied through the sync applier.
- **C, misplaced bound lines:** bound entries whose bank line sat on another cash account or, dated up to 31 Oct, on
  Outstanding; moved to the bank.
- **D, stale copies (144 cancelled):** PGRE September statement lines PGRE deleted, and entries PGRE cancelled.

## Bank card (`bank_card_historical_payments.py`)

Odoo 19 shows a card's Balance as the statement's running balance plus every payment booked straight on the bank.
Payments dated up to 31 Oct sit inside the first statement's opening balance, so the card counted them twice (J310
+30.27M). Their outstanding account was set to the method's Outstanding account; entries stay on the bank, no payment
changed state. Re-run after pass 2 for the three payments pass 2 put on the bank.

## Pass 2 (`bank_fix_leftovers.py`, afternoon) — the items pass 1 held

| Step | What | Effect at 31 Oct |
|---|---|---:|
| pgi_merge | Park INV had two journals "PGI Mashreq Bank" (J440 101034, J441 101035) for one PGRE journal: J441's 79 lines moved to J440, J441 archived, journal binding to J440 | |
| pgi_statement | the November PGI statement (file "PARK INV", account 019120193753) sat on Park Group Investment's J225; moved to J440 with the bank account | |
| bank_methods | J440's payment methods posted straight to the bank; set to Outstanding. J310's 24 November payments were on the bank too: moved to Outstanding so their statement lines can match them | card J310 −469,428.80 |
| to_bank | PCSH6/2026/00332 (= PGRE PCSH6/2026/00329) and PBNK12/2026/00207 (= PGRE PBNK12/2026/00122) moved from Outstanding to the bank | J376 +10,663; J136 −26,040 |
| to_bank_trace | 4 Park INV payments of 5 and 30 Oct, same | J440 −25,279 |
| to_cash | PCSH11/2026/00067 is a Cash Decca receipt (as in PGRE), not escrow | J310 −28,500 |
| cancel_pgre | MISC/2026/05/0014 [PRES]: PGRE cancelled it | J136 +2,151.03 |
| extra_j136 | PBNK12/2026/00112: a receipt PGRE does not have; INV/2026/00567 [PRES] re-matched to PBNK12/2026/00132 (residual 560.64 = PGRE) | J136 −5,486.60 |
| extra_j310 | PBNK8A/2025/00260 and PBNK8A/2026/00202: one receipt more than PGRE on those days. INV/2025/01139 (installment 30, raised early by the receipt route) cancelled; the generator raises it on schedule. Receipts re-matched as PGRE | J310 −19,554.62 |
| copy_pgre | receipt PCSH6/2024/00017 (deleted in Odoo) and the Aiwa PDC batch entries BNK3/2026/00067 and 00064 (taken off the sync hold list) copied from PGRE | J376 +50,000; J307 −33,028 |
| B for J576/J440 | the 26 escrow-to-retention transfers sat on parent account 2250 "Rak Bank Retention - PBR1": moved to 101054; Park INV's PGI lines on parent account 2247 moved to 101034; 14 November PGRE entries copied | J576 +1,418,693.57 |

Logs: `evidence/after/bank_fix_pass6..11_20261201.txt` (kept out of git: customer names).

## Left for a person

- **Finance:** agency receipt BP/2026/07/0034 (AR 9,777.31 on the J310 buyer) is now open. It had been "paid" by
  PBNK8/2026/00205, which PGRE applies to INV/2026/00908.
- **Finance:** two Park INV drafts, ChqP/2026/11/0004 (9,497) and BP/2026/11/0006 (17,077.50), use a different
  counterpart account than PGRE ("PDC Issued" vs "PDC Payable", "Accrued - Commissions" vs "Other Commission Payable").
- **Receipts with an open credit:** PBNK12/2026/00169 10,000 (30 Nov; PGRE applies it to an invoice Odoo has cancelled),
  PBNK8/2026/00199 243.91, PCSH6/2026/00333 0.25. Odoo invoices on its own schedule, so the invoice sets differ from
  PGRE by design; only these open amounts are real.
- INV/2025/00007 [PRED] keeps 0.20 open (the known 0.20 cascade).
- PBNK8A/2026/00224 stands in for PGRE PBNK8/2026/00253 (same receipt, dated a day earlier); the trace lists the
  pair as DUP + ELSEWHERE that cancel out.
- 393 payment method lines on other bank journals (mostly the "Bank" journals of companies 58-63) also post straight
  to the bank. Harmless until a statement is imported there; fix as J440 (`STEPS=bank_methods JID=<journal>`).

## Scripts (in `scripts/`, run in `odoo shell` on the server)

`bank_trace_vs_pgre.py` (read-only classifier; CUT, OUT, JOURNALS, TWIN), `bank_fix_vs_pgre.py` (PHASES=ABCD, COMMIT=1),
`bank_fix_leftovers.py` (STEPS, COMMIT=1), `bank_card_historical_payments.py` (COMMIT=1), read-only diagnostics
`bank_fix_diag_twins.py`, `bank_fix_list_missing.py`, `bank_fix_inspect_dups.py`, `bank_gap_check_pgre.py`,
`bank_gap_trace_pgre.py`, and the statement setup/import scripts `bank_statement_setup.py`,
`bank_statement_import_ubl.py`, `bank_catchup_pgre.py`. Each script names its own checks in its docstring.

**After any re-mirror or sync catch-up:** run the trace (CUT=2026-10-31) before reconciling statements.

## Month close and soft locks (1 Dec 2026, evening)

Rule (owner, 1 Dec): a month closes for a company when every account except receivables and revenue
(`asset_receivable`, `income`, `income_other`) has the same posted movement in Odoo and PGRE (companies and accounts
paired by name). Check: `scripts/month_close_check.py` (`UNTIL=2026-11-30 QUIET=1`, read-only), detail in
`evidence/month_close_check_20261130.csv` (not for git: account names include people).

Soft lock (`fiscalyear_lock_date`) = day before the first failing month; applied on prod, backup of res_company
`/root/LAST_LOCK_DATES_20261201T195424Z.dump` (all lock dates were empty before):

| Company | Soft lock through | First failing month |
|---|---|---|
| 1 Park Residency | 2025-05-31 | 2025-06 |
| 58 Park Group Investment | none | 2024-01 (first month) |
| 64 Park Homes | 2024-01-31 | 2024-02 |
| 65 Park Real Estate Development | 2023-06-30 | 2023-07 |
| 66 PBR Real Estate Development | 2023-10-31 | 2023-11 |
| 67 AIWA | 2024-11-30 | 2024-12 |
| 68 Park Inv Properties | 2025-05-31 | 2025-06 |

Odoo 19 does not refuse an entry dated in a locked month: it posts it on the first open date (tested, rolled back).
The PGRE sync crons (67, 68) are off since 23 Nov; if they are switched on, back-dated PGRE changes land in the first
open month. Undo: set the date back to empty per company (Settings > Accounting > Lock dates) or restore the dump.

What blocks the following months (2,162 company/account/month differences; only 4 of 351 company/account pairs net
to 0 by 30 Nov, so it is not timing): the same accounts differ at group level too, so it is not only company placement.
Example found: RAK escrow PBR1 exists twice in Odoo, 2640 = PGRE to the cent (30,125,371.51 at 31 Oct) and 2249
(9 Oct migration, parent chart) still holding 31 lines / 7,630,426.71 that PGRE does not have. Same pattern on
Mashreq escrow PBR2 (2244, 18 lines). Largest open accounts: intercompany payables (PBR1/PBR2/PGI/IC3 payable),
advance from customer, commission (payable/expense), cash Deca/AJ, payables.
