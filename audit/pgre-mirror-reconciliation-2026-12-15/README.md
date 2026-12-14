# PGRE mirror reconciliation — 15 Dec 2026

Scope: **pgre.sgctech.ai** (containers `pgre_clone_odoo` / `pgre_clone_db`, database `pgre_clone`).
Owner instruction: pgre.odoo.com is the source of truth for receipts, journal entries,
invoices and allocations, and the mirror must never miss one. PGRE itself is read only.

## Result

| Check | Match |
|---|---|
| Receipts / payments | 3,762 / 3,762 |
| Journal entries and invoices | 13,232 / 13,232 |
| Posted entries, line by line (account, debit, credit) | 15,551 / 15,551 |
| Allocations (partial reconciles, per document pair) | 8,103 / 8,103 |
| Live documents only on the mirror | 0 |

Six partner display names differ cosmetically and were left as they are.

## Why the mirror drifted

1. The `sgc_pgre_sync` poller follows a write_date cursor. A record written on PGRE before the
   cursor existed is never fetched, and the nightly reconciler only handles deletions and
   amount/state drift, never "exists on PGRE, missing here".
2. The poll skips PGRE installment invoices (Parkgroup prod rule, 13 Nov 2026), and the
   clone-only auto-match cron (`pgre_payment_autoreconcile`) allocated receipts by its own rule
   and raised its own installment invoices.
3. The deployed sync has no allocation copier, its posted-correction cron was off on the clone
   and refuses twin-named accounts, and re-posting an invoice re-derives its receivable account
   from the partner instead of keeping PGRE's.

## What answers what

| Question | Artefact |
|---|---|
| Does the mirror equal PGRE (records, allocations)? | `scripts/recon_full.py` (read only, writes CSVs to `/var/lib/odoo/recon_<RUN>/`) |
| Are posted entries identical line by line? | `scripts/recon_lines.py` (read only) |
| How is it kept equal from now on? | `pgre_mirror_guard/` — clone-only Odoo module, hourly cron |

The CSV output names customers, so it stays on the server and is not committed (public repo).

## pgre_mirror_guard

Hourly cron "PGRE Mirror: check and repair against pgre.odoo.com". Each run compares the full
id sets, entry lines and allocations with PGRE and repairs from PGRE through the sync's own
applier and bindings: imports what is missing, binds a mirror document that is the same as an
unclaimed PGRE one, rewrites changed entries (reopen, rewrite, copy PGRE's line accounts, post),
cancels what PGRE cancelled, and replays PGRE's allocations in PGRE order. Each run writes one
summary line to the PGRE Sync Log (`info` = all match, `conflict` = differences listed in the
payload). It never deletes a mirror-only document; it reports it.

- `pgre_mirror_guard.repair` = `1` repairs, `0` reports only.
- Caps per run: 200 records, 300 moves for allocation replay. Above that it stops and asks for a person.
- The auto-matcher stays off: `pgre_clone.auto_match_enabled` = `0`, cron inactive.

Deploy: copy `pgre_mirror_guard/` to `/root/pgre_clone/addons/` (clone-only path; never to
`/opt/odoo/deploy/sgc-rent-mt/addons`, which Parkgroup prod shares), then restart `pgre_clone_odoo`.

Run the scripts and the test inside the clone:

```bash
docker exec -i -e RUN=<tag> pgre_clone_odoo odoo shell -c /etc/odoo/odoo.conf -d pgre_clone --no-http < scripts/recon_full.py
docker exec pgre_clone_odoo odoo -c /etc/odoo/odoo.conf -d pgre_clone --test-enable \
  --test-tags /pgre_mirror_guard -u pgre_mirror_guard --stop-after-init --http-port=8199
```

Backup taken before any change: `/root/pgre_clone/backups/pre_mirror_recon_20261215.dump`.
