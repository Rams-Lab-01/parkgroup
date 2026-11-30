# PGRE Requirements Pack — Finance (Priority 1) + CRM (Priority 2) — 2026-11-09

**Target tenant:** `pgre.odoo.com` — Odoo 18.0+e Enterprise, DB `pgre-main-23539443`, Odoo.sh branch, 7 companies, AED.
**Authoritative live probe:** 2026-11-09 via `odoo_mcp/doctor.py` + `odoo_mcp/pgre_client.py` (Evidence: `evidence/live_snapshot_2026-11-09.md`).
**Aligned to:** Park Group Master Operating Model v1.0 (2026-10-28) G1-G9 / M0-M6, sgc-ops-audit 2026-10-24 D-01..D-17 + gates G-*, DLD/admin-fee audit 2026-11-07/08, PRY relink 2026-11-07, total-paid repair 2026-10-26, park-residency inventory 2026-10-26, PLAN_sales_compliance_gates R1-R5.

## What this pack is / is not

- **Is:** a build-ready requirements catalogue for fixing PGRE itself (config + Studio + API + external middleware where SaaS cannot fix), not for the Odoo 19 `sgc_mt_parkgroup` tenant. Odoo 19 fixes you already shipped (fee engine 19.0.2.134, SPA-sign block, buyer rematch) are the *pattern* to port back into PGRE rules, not code to copy.
- **Is not:** an Odoo Online custom-module build. PGRE cannot install third-party code; anything requiring Python must be built as (a) Studio automations / server actions, (b) external sync service, or (c) formal decision to move off SaaS. Architect flagged this as a feasibility blocker — each row states its mechanism.
- **Constraint baked into every estimate:** no direct SQL, no file-system access, read-only audits until a gap row is approved; every data fix needs a rehearsal on a clone, backup, and audit note.

## How to use this pack

1. Start at **§2 Live snapshot** — what PGRE actually holds today (reproducible).
2. Then **§1 Master GAPS table** — `GAPS/ISSUES | Defects/Missing Effects | Solution | Estimated Effort (hrs)` sorted Finance-first, then CRM, as requested.
3. **§3 Requirement detail** — for each gap: objective, scope in/out, data model, workflow, controls, acceptance test, owner, depends-on.
4. **§4 Alignment map** — every gap traced to Operating Model G1-G9 / M0-M6 and audit D-*/G-*.
5. **§5 Phasing & total** — M0 (control) → M1 (cash & ownership) → G1-G9 scale, with hours sub-totals.
6. **§6 Decisions required** — OD-01..OD-16 + new PGRE-only decisions (auth model, refund policy, escrow target).
7. **§7 Acceptance & UAT** — measurable end states (e.g. "unpaid residual = AED X, 0 lines >60d without owner").

## Deliverables in this folder

| Path | What |
|---|---|
| `deliverables/01-pgre-finance-crm-requirements.md` | This file (full requirements + master table) |
| `evidence/live_snapshot_2026-11-09.md` | Raw live counts from PGRE probe |
| `scripts/probe_pgre_finance_crm.py`, `probe2.py`, `probe3.py` | Re-runnable probes (env from `odoo_mcp/.env`) |

## Effort basis (read before quoting)

- **Hrs = build + data fix + test + docs, single skilled Odoo admin / Python dev at blended rate; excludes business time for cleaning buyer data.**
- **SAAS-CONFIG** rows are Studio/config only (2-8h each). **MIDDLEWARE** rows need an external Python service (20-60h). **RE-MIGRATION** rows are manual finance exercises (30-80h of finance time, not dev).
- Estimates assume PGRE stays on Odoo.sh; if you move to self-hosted Odoo 19, middleware rows collapse to ~30% (native modules). Decision OD-17.

