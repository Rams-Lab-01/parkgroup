# Journal Voucher -> Bank/Cash journals, PGRE, 19 Nov 2026

Finance asked (reconciliation meeting, 19 Nov) for bank entries to leave Journal Voucher (MISC) so bank
payments, receipts and intercompany can be told apart. The user lifted the PGRE read-only rule for this job only.

## Result (verified live, scripts/verify.py)

| | Entries |
|---|---|
| Safe set (statement agrees, not in register, no matching, no payment/statement link) | 1,119 |
| Moved: posted in new journal, new number, `Was MISC/...` in reference, every line identical | 1,108 |
| Not moved: account "ACT External Commission Expense" only allows other journals (MISC/2025/10/0047, 0048) | 2 |
| Not moved: transfer in a company with no Interbank journal | 9 |

Each moved entry has a note: reason, every bank/cash line with the bank statement row that proves it,
and the attachment status. 132 PGI cash entries had no statement/cash-book row: Ibrahim and Azzum were tagged.

Owner rule 19 Nov (now in proof.requirement): a cash receipt needs nothing; a cash payment needs only the
voucher signed by the recipient attached; bank lines need a statement row. Open To-Dos after the rule:
48 cash payments with no attachment, "Attach the voucher signed by the recipient", one each for Ibrahim and Azzum.

Round 3 (register "NO ENTRY - SUPPORTED"): 277 more moved and verified (pilot 10 + 267). Proof = the statement rows the
register lists for each bank line, summing to the line to the cent (proof.register_proof); the note lists every row.
Held from that group: 90 with a rounding gap (85 under AED 1), 24 with no rows cited, 2 only partly in the register,
78 transfers/lumps, 36 with matched lines.

Round 4: 7 entries matched one-to-one to bills moved with scripts/rematch.py (same 10 line pairs re-matched, all 10 bills still paid, verified). The other 29 of the 36 matched entries stay (partial or multi-line matches).

Round 5 (statement rows from PGD-Funds (4).xlsx, scripts/funds_match.py, Alaan Card excluded): 138 moved and verified.

Round 6 (notes, scripts/fixnotes.py + reformat.py): old-rule notes deleted (cash entries are never searched for a
cash-book line); every moved entry now has one plain-text log note, one item per line (1,880 old versions removed).

Round 7 (cash, owner rule): 350 moved and verified (pilot 10 + 340). Receipts need nothing; 250 payments with no
attachment have "Attach the voucher signed by the recipient" To-Dos for Ibrahim and Azzum. Held: 49 cash adjustments,
26 large cash entries with no evidence.

Round 8 (31-Oct reconciliation check, scripts/recon31_check.py; MISC numbers repeat per company, resolved by bank label/
sheet, date and amount): 12 PGI cash payments (register SUPPORTED, held in round 3 only for statement-row gaps) moved and
verified. The other 322 named there stay: 137 register REVERSE, 108 lump/month-end/split, 48 duplicates to cancel,
18 transfers with no Interbank journal, 11 AMEND (reports/JV-Still-In-Journal-Voucher-31Oct-Recon-19Nov2026.xlsx).

**Total moved: 1,892.** Open voucher To-Dos: 310 entries (48 + 250 + 12), one each for Ibrahim and Azzum.

Out of scope, still in Journal Voucher: the rest of the 878 register entries (343 REVERSE, 20 AMEND, 9 mixed), 84 lumps to split,
918 with no statement check, 1,178 real journal vouchers (intercompany, owner accounts, accruals).

## Files

- `scripts/mover.py plan|apply <ids>`: the only writer; guarded calls; restores an entry on any failure
- `scripts/proof.py`: reason, bank-line proof, cash rule; `scripts/test_requirement.py` checks the rule
- `scripts/verify.py`: independent read-back of all 1,119 against the pre-move dump
- `scripts/backfill.py`, `scripts/adjust.py`: notes on the first 482, To-Do changes under the cash rule
- `evidence/`: pre-move dump, every plan/apply/backfill/adjust log (before/after per entry)
- Statement source: `PGD-Bank-Reconciliation-Report-17Nov2026.xlsx` tab Bank Statement Transactions (rows only)

Changes made in PGRE do not flow to Odoo 19 (sgc_mt_parkgroup).
