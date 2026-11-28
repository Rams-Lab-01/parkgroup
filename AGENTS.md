# AGENTS — Parkgroup Odoo Addons

## Project Overview
This repository contains custom Odoo 19 addons for Parkgroup's real estate brokerage platform.

## Workspace Layout
The repository root doubles as the working directory (reorganised 2026-10-21).
Only `addons/`, `recon_work/`, `odoo_mcp/`, `vps_mcp/`, `audit/` and `.github/` are version-controlled.

```
addons/            Odoo 19 addon source (tracked)
recon_work/        reconciliation working data (tracked)
odoo_mcp/ vps_mcp/ MCP tooling (tracked)
audit/             dated audit/engagement workspaces: deliverables, evidence, scripts (tracked)
scripts/           one-off dev scripts: odoo/ ops/ db/ assets/ migration/
docs/              notes, plans, email templates        (not tracked)
data/              source workbooks (.xlsx)             (not tracked)
reports/           generated PDF / HTML deliverables    (not tracked)
assets/images/     image and media assets               (not tracked)
archive/           superseded artifacts, session logs, migration batches
projects/          self-contained project workspaces (own git repos)
backups/           database dumps
```

Anything added to the root outside these folders should be placed in the matching
category folder, not left loose. `docs/RECOVERY_2026-10-21.md` records the
reorganisation and the files that could not be recovered.

### `audit/` convention

Each engagement gets its own dated folder: `audit/<topic>-<YYYY-MM-DD>/`.

```
audit/<topic>-<date>/
  README.md        index: which artefact answers which question, launch instructions
  deliverables/    the numbered artefacts (01..11) + evidence/ for machine output
  evidence/        raw discovery transcripts (SQL output, service logs)
  scripts/         the SQL / shell used for discovery, kept so claims can be re-run
  simulation/      interactive simulations (static, no build step, vendored deps)
```

Simulation convention: the decision engine is DOM-free so the browser and the
headless harness (`simulation/tests/run-scenarios.mjs`) execute identical logic,
and every rule must trace to the live implementation. Where the live system does
**not** enforce a control, the simulation must reproduce that gap rather than
invent an idealised one.

## Odoo Version
**Target: Odoo 19**. The manifests declare version `19.0.x.x`. All code uses Odoo 17+ idioms
(`from odoo.fields import Domain`, `models.Constraint`, `models.UniqueIndex`).

## Module Layout
```
addons/
  sgc_pdc_management/          — Post-dated cheque (PDC) register and alerts
  sgc_broker_registration/     — UAE broker onboarding portal + compliance
  sgc_escrow/                  — Escrow management
  sgc_offplan_rental_property_management/  — Base property/tenancy module (dependency)
  sgc_property_lead_journey/   — CRM lead spine for property sales (lead → EOI → booking → SPA)
  sgc_crm_dashboard/           — CRM dashboard (pipeline / aging / source / owner / leaderboard)
  sgc_employee_badges/         — gamification badges + leaderboard (standalone; no longer used by sgc_crm_dashboard)
```

## Key Dependencies
- `sgc_pdc_management` depends on `sgc_offplan_rental_property_management` (sale.contract, tenancy.details, rent.invoice, property.details)
- `sgc_broker_registration` depends on `base`, `mail`, `contacts`, `portal`, `website`
- `sgc_property_lead_journey` depends on `crm`, `sale_management`, `website`, `sgc_offplan_rental_property_management`, `sgc_property_eoi_workflow` — links `sale.contract.lead_id` to `crm.lead` and drives the lead stage from the contract state
- `sgc_crm_dashboard` depends on `crm`, `sale_management` only (no leaderboard / `sgc_employee_badges` / `website`; the property module is optional at runtime) — the CRM dashboard used in `odoo19-sgc`; stage ids are resolved by name so it also fits this tenant's New/Qualified/Proposition/Won pipeline. Requires `sgc_realestate_brokerage_template.excludes` to be overridden (it is listed there as an audit-quarantined module)
- `sgc_employee_badges` depends on `gamification`, `hr_gamification`, `crm` and extends `hr.attendance` → requires `hr_attendance` installed
- Retired (superseded): `sgc_crm_marketing_dashboard` (bespoke board) and `sgc_realestate_dashboard`
- `sgc_crm_dashboard` UI notes: one OWL page (`crm_dashboard` action) plus a **Wall Screen** action (`crm_dashboard_screen`) that opens the same page in screen mode (fullscreen, 60s refresh, auto-scroll, news ticker from `crm.dashboard.get_ticker`; optional banner via system parameter `sgc_crm_dashboard.ticker_message`). Developer/project/broker/RM blocks come from `crm.dashboard.get_property_overview` and degrade to empty states when the property module is absent. Brokers = external `property.commission.line` recipients, RMs = internal `manager` recipients. The old public `/dashboard/big-screen` page was removed. Charts and count-up animation must run from `onPatched`, never from timers.

## Testing
Tests are tagged `post_install` (`-at_install`), so they run after all modules are installed.

### Run all module tests
```bash
odoo-bin -d <db> -i sgc_pdc_management,sgc_broker_registration --test-enable --stop-after-init
```

### Run a specific test class
```bash
odoo-bin -d <db> --test-enable --stop-after-init \
  --load=web,python3 -i sgc_pdc_management,sgc_broker_registration \
  --test-tags="post_install" \
  -r root -p odoo
```

### Test files
- `addons/sgc_pdc_management/tests/test_pdc.py` — workflow, cron batching, access rights, reports
- `addons/sgc_broker_registration/tests/test_portal_flow.py` — full HTTP portal flow, abuse protection
- `addons/sgc_broker_registration/tests/test_validators.py` — email/phone/IBAN/Emirates ID validators

## Production Deployment Notes

### Required `odoo.conf` settings
```ini
proxy_mode = True          # Required: captures real client IP for IP rate-limiting
database.secret = <strong-secret>  # Required: HMAC-SHA256 hashing of verification codes
```

### Mail queue
- Both modules use `force_send=False` for transactional emails (queued).
- Ensure the mail queue cron (`ir.cron delivery` / `Mail Queue`) is active.
- Configure `mail.catchall.domain` and valid `email_from` for outbound mail.

### Cron jobs
Two daily cron jobs are created on install:
- **PDC**: `PDC: notify upcoming and matured cheques` — `sgc.pdc.cheque._cron_notify_cheques()`
- **Broker**: `Broker compliance: licence and document expiry alerts` — `sgc.broker.application._cron_check_expiries()`

Both use progressive batch commits and will auto-resume via the scheduler on large datasets.

### Multi-company
- PDC cheques are multi-company (`company_id` record rule).
- Broker applications are single-tenant (UAE regulatory context).

## Common Commands
- **Upgrade a single module**: `odoo-bin -d <db> -u sgc_broker_registration --stop-after-init`
- **Install a module**: `odoo-bin -d <db> -i sgc_pdc_management --stop-after-init`
- **Check module status**: SQL: `SELECT name, state, latest_version FROM ir_module_module WHERE name LIKE 'sgc_%'`
