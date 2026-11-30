# PGRE mirror fixes — 30 Nov 2026

One-off `odoo shell` scripts that brought `sgc_mt_parkgroup` (Odoo 19) in line with PGRE (pgre.odoo.com, read only;
analysis on its copy `sandbox18`). Every script runs in one transaction and rolls back unless `COMMIT=1`. Each was
rehearsed on a restored copy of prod (`/root/pgnum/rehearse.sh` + `run_odoo.sh`) before running on prod, with a
`pg_dump` taken first (`/root/backups/LAST_*`).

Plan files (`*_plan.json`, `decisions.csv`) and reports hold customer names, so they stay on the server
(`/root/pgnum/overlay/pgnum`) and in the untracked `reports/` folder. They are not in this repository.

| Order | Script | What it did on prod | Backup |
|---|---|---|---|
| 1 | `pgre_renumber.py` | Gave Odoo entries PGRE's numbers and removed 44 duplicates | `LAST_PGRE_RENUM` |
| 2 | `project_company_move.py`, `project_move_checks.py` | Moved PBR I / PBR II / PGV projects, units, contracts and leads to their owner companies (65 / 66 / 67) | `LAST_PROJECT_MOVE` |
| 3 | `wrong_company_fix.py` | Re-raised 97 PBR installment invoices from company 1 in the owner company and cancelled 29 duplicates | `LAST_WRONG_COMPANY` |
| 4 | `receipt_rebuild.py` | First per-group re-match attempt. Superseded by step 5 and kept for the record | — |
| 5 | `receivable_rebuild.py` | Released Odoo's own receipt matches and applied PGRE's at PGRE's amounts. Cancelled 173 early or duplicate installment invoices and the AR-MIG balancing entries in companies 1, 65 and 66 (`PLUG=1`) | `LAST_RECEIVABLES` |
| 6 | `receivable_catchup.py` | Brought in the receipts and fee PGRE posted after the sync paused, through the sync's own applier. Re-posted payments whose entry kept a pre-edit amount. Raised PGRE-paid early installments from Odoo's lines. Re-matched each linked group, keeping a group only if more documents end up agreeing with PGRE and none stop agreeing | `LAST_CATCHUP` |
| 7 | `receivable_link_fix.py` | Pointed 86 documents at the contract on PGRE's unit. Then, with `PARTNERS=1`, re-billed 207 documents to the contract buyer at the owner's request on 30 Nov, re-creating every match at the same amount | `LAST_LINKFIX`, `LAST_REBILL` |
| 8 | `held_duplicates_fix.py`, `hang_lines_on_twins.py` | Pointed 7 installment lines that still sat on cancelled invoices at PGRE's posted invoice, so the daily generator does not raise duplicates | `LAST_HELDDUP`, `LAST_HANGLINES` |

Result: 9,088 of 9,118 PGRE-matched receivable documents in companies 1, 65 and 66 carry PGRE's open balance, and no
invoice's payment status disagrees with its balance. The rest is listed in the reports.

## Traps learnt

- Never export with `psql -A -F'|'`: refs contain `|` and rows are silently dropped. Use `--csv`.
- `reconcile()` always applies min(residuals). Matching at PGRE's exact amounts needs direct
  `account.partial.reconcile` creation followed by `account.full.reconcile` for fully matched sets.
- The sync writes an edited amount onto a posted payment, but the journal entry never follows. Draft and re-post it.
- Re-posting a payment re-matches its remembered invoices by itself. Only add the matches that are still missing.
- Changing the partner makes Odoo pick the receivable account again. Pin `destination_account_id`.
- Migrated receipts are plain entries: the header partner does not reach the lines.
- An installment line left on a cancelled invoice is raised again by the daily generator. Hang it on the posted twin.
- The prod output folder must be `chmod 777` (the container's odoo user writes to it).
