# Changelog

## [19.0.2.140] - 2026-11-09 — Receivables Aging is now invoice-due based

### Fixed
- The **Receivables Aging** chart was using contract last-activity age, so its
  buckets did not add up to the overdue figure. It now ages the same plan-backed
  posted invoices by `invoice_date_due`:
  `Current`, `1-30`, `31-60`, `61-90`, `90+`. The four overdue buckets sum
  exactly to the Plan Overdue / `Overdue - Customer (Plan)` amount.

## [19.0.2.139] - 2026-11-09 — Overdue boundary aligned with aging (< today)

### Changed
- Plan overdue (`sale.contract.plan_overdue_amount` and
  `property.project.kpi_overdue_amount`) now uses `due_date < today`, the same
  boundary as Odoo invoice aging. An installment due **today** is "Current",
  not overdue. This removes the last due-today difference between the dashboard
  plan overdue and the invoice `Overdue - Customer (Plan)` filter.

## [19.0.2.138] - 2026-11-09 — Installment auto-invoice restored (5 days before due)

### Fixed
- The installment auto-invoice automation was missing from the deployed module:
  no `_cron_generate_due_invoices` method and no `ir.cron` record existed, so
  due installments were never invoiced and the plan overdue could not agree
  with invoice aging.
- Added `sale.contract.installment._cron_generate_due_invoices(days_before=5)`:
  daily, invoices installments due within 5 days, posts them, applies open
  customer advances, and re-issues cancelled invoices.
- Added the **Sales: Generate due installment invoices (5 days before)** cron.
- Added `_backfill_due_invoices()` for the one-off arrears backfill (already-due
  uninvoiced lines).
- `_generate_invoices()` now re-issues a cancelled invoice instead of skipping
  the line, reuses the contract's OC reference on the generated invoice so the
  PGRE sync can match it, and applies open advances after posting.

## [19.0.2.137] - 2026-11-09 — Overdue reconciliation (dashboard ↔ invoices)

### Fixed
- Sale contract **Invoices** smart button now lists every invoice linked to the
  contract — installment invoices, `sold_id` and `sgc_sale_contract_id` — not
  only the invoices generated from installments. Migrated, fee and commission
  invoices no longer disappear from the contract.
- Dashboard **Plan Overdue** drill-down keeps the active project / sale type /
  status / date filters and restricts the list to sold contract states, so the
  contract list total matches the KPI card.
- **Unit Payment Monitor → Overdue** now restricts to sold contract states,
  matching the dashboard and excluding booked/cancelled contracts.
- Dashboard **Plan Overdue** card sub-line now shows the invoice-backed slice
  (`invoiced_overdue_amount`), which is exactly the total returned by the
  `Overdue - Customer (Plan)` invoice filter.

### Added
- `account.move.sgc_plan_installment_ids` (reverse of
  `sale.contract.installment.invoice_id`).
- Invoice search filters **Overdue - Customer (Plan)** and
  **Overdue - Non-Plan** so plan-backed receivables can be separated from
  commission, fee and duplicate invoices.

### Changed
- Overdue labels now read **Plan Overdue Amount / Plan Overdue Instalments** and
  the dashboard card reads **Plan Overdue**, making the payment-plan basis
  explicit and distinguishable from the all-invoice receivables figure.

## [19.0.2.136] - 2026-11-08 — Developer suite identification

### Changed
- Module display name is now **SGC - Developer Property Management** so the
  developer workspace is clearly distinguished from the brokerage workspace
  (`sgc_brokerage_property_management`). Technical name is unchanged.
- Lease Brokerage Agreement report: partner-field access guarded for tenants
  without `sgc_broker_registration` / KYC fields (fresh Layer 3 templates).

## [19.0.2.136] - 2026-11-08 — Lease Brokerage Agreement (Broker & Tenant)

### Added
- `report/lease_brokerage_tenant_template.xml`: RERA/RL/RB / No.2 / Vr.3
  "Lease Brokerage Agreement between the Broker and Tenant", printed from a
  `rent.contract`. Two pages: Broker / Tenant / Property details, then
  Commission & Agreement Period plus the two signature blocks.
- `action_report_lease_brokerage_tenant` report action bound to
  `rent.contract` (Print menu), using the shared property-report paperformat.
- DLD light-green theme (`o_pmg_theme_dld`, `#ABCAA2` bands with black text)
  and the gov-emblem + RERA + DLD header variant used by the official Word
  templates. Optional `report_revision` line in the shared footer.

## [19.0.2.135] - 2026-11-08 — DLD / RERA official report identity

### Changed
- `report/property_report_common.xml`: the shared property-management
  design system is now an exact replica of the DLD / RERA paper forms:
  Government of Dubai + RERA + Dubai Land Department logo band repeated on
  every page, Arabic-over-English titles, solid green `#37983F` section bands
  (navy `#252C50` for the Ejari tenancy family), 1 px DLD grid with `#EDEDEE`
  label cells, and the DLD vision footer with `www.dubailand.gov.ae`.
- `report/paperformat_data.xml`: A4 margins 27/16/14/14 mm to reserve space
  for the repeated header and footer bands.
- All property-management report templates: bilingual section banners, Arabic
  report titles, and RERA/Ejari theme classes. The tenancy contract uses the
  Ejari navy theme; the remaining reports use the green RERA theme.

### Added
- `models/core/res_company_report.py`: `_pmg_font_css()` and `_pmg_logo()`
  helpers that inline the report fonts and the official logo assets as data
  URIs (wkhtmltopdf cannot fetch fonts by URL and the print container has no
  Arabic font installed).
- `static/fonts/NotoNaskhArabic-{Regular,SemiBold,Bold}.ttf`,
  `static/img/dld/{gov_dubai_red,gov_dubai,rera,dld_full,dld_seal}.png`.
- `docs/DLD_REPORT_STYLE.md`: tokens, layout, themes and how to add a report.

All notable changes to this module are documented in this file.
Format based on Keep a Changelog; versioning follows the module manifest
(`19.0.x.y.z`).

## [19.0.2.12] - 2026-09-04 — Production readiness for live deployment

### Dropped
- `sgc_realestate_website` standalone module: removed from the deliverable by
  owner decision. It queried a non-existent `property.property` model, rendered
  four undefined QWeb templates, used a wrong `t-call` prefix and shipped no
  `main.css`; repair cost exceeded the value of a second public front-end.
- `sgc_rental_portal` standalone module: its models were already merged here;
  installing both modules together causes an ORM registry collision
  (`portal.connector`, `portal.lead`, `portal.sync.log`,
  `property.portal.line`, `xml.feed.config` duplicated).

### Added
- `__manifest__.py` reconstructed (was missing from the packaged tree):
  depends (mail, contacts, product, account, crm, maintenance, portal,
  website), full data/view load order, OPL-1 license, images, banner.
- `models/core/property_wizards.py`:
  - `property.publish.wizard` transient model, reconstructed from its shipped
    form view (`views/website/property_publish_wizard_views.xml`) and launching
    action (`property.details.action_open_publish_wizard`).
  - `booking.wizard` transient model + form view, reconstructing the
    `Create Booking` stat button on `property.project`; creates a
    `property.vendor` booking with a `property.vendor` sequence reference.
- HMAC-SHA256 signature enforcement on the inbound lead webhook
  (`/portal-webhook/<code>`): `portal.connector.webhook_secret` (random,
  `copy=False`, admin-only visibility), `X-SGC-Signature: sha256=<hex>` over
  the raw request body, constant-time comparison, fail-closed on empty secret,
  rejection logging to `portal.sync.log`, and a `Regenerate` button on the
  connector form. Previously the endpoint accepted unauthenticated writes from
  anyone who could guess a portal code.
- Feed pagination on `/portal-feed/<code>`: `offset` and `limit` query
  parameters, default `limit=200`, hard cap `limit=1000`, with `offset`,
  `limit` and `count` attributes echoed in the response XML. Previously a
  portal pulling the full catalogue forced an unbounded in-memory XML build.
- `ops/` ten-tenant production toolkit:
  `provision.sh`, `deprovision.sh`, `backup.sh`, `restore.sh`,
  `upgrade_tenant.sh`, `lib.sh`, `ops.env.example`,
  `fail2ban/odoo-login.conf`. Legacy staging scripts moved to `ops/legacy/`.
  Every backup bundles the database **and the filestore**; bundles are
  integrity-checked before being considered valid.
- `LICENSE` (OPL-1), this `CHANGELOG.md`, and `PRODUCTION.md`.

### Fixed (install blockers — all caught by a live Odoo 19.0 install)
- ACL rows referencing 14 models that do not exist in the codebase (wizards
  and transient helpers dropped during the original merge): rows removed;
  the two reconstructed wizards received proper ACLs. On Odoo 19 these rows
  aborted the install with `null value in column "model_id"`.
- `type="html"` fields containing escaped text (Odoo 19 data-file schema
  requires element children for `type="html"`): attribute removed, which
  stores the identical string.
- `body_html` and `help` fields containing raw XML elements with no `type`:
  set to `type="xml"` (identical stored value, schema-conformant).
- `ir_cron.xml` used the `doall` field, removed from `ir.cron` in Odoo 19.
- `views/core/rent_contract_view.xml` (inherit) loaded before its base view:
  manifest order corrected; XPath `@name='button_box' ` trailing-space typo
  fixed.
- Self-inheriting template `portal_my_lease_detail` with an invalid XPath:
  the `Signed Electronically via Portal` badge was merged into the base
  template (guarded to `rent_contract`), the broken inherit file deleted.
- Dead `Statistics` dashboard menu pointing at client actions
  (`property_dashboard` / `property_availability`) whose OWL components do not
  exist: menu and dead actions removed.
- `Employees` menu cross-referencing `hr.open_view_employee_list_my`: removed
  instead of pulling the `hr` module into `depends`.
- `agreement_template_test.xml` (a literal "Test Template" record shipped as
  production data): deleted.
- `controllers/website.py` (empty stub): deleted.
- Website menu "Properties" pointed at `/properties` where the route is
  `/offplan/properties`: URL corrected.
- Mail templates `active_contract` and `tenancy_reminder` referenced a
  non-existent `tenancy_details_report_id` report action; `property_sold`
  referenced a non-existent `property_sold_report_template_id`. The dangling
  references were removed / repointed to the existing
  `action_report_sales_purchase_agreement`.

### Verified (real runtime, Odoo 19.0 source build)
- Fresh database install: `Modules loaded.` with zero errors.
- Upgrade pass (`-u`): zero errors, idempotent.
- Live HTTP: `/web/login` 200, `/offplan/properties` 200 public,
  `/my/dashboard` 200 authenticated (portal user login round-trip).
- `/portal-feed/<code>`: 401 without token, 200 with token, pagination
  attributes present.
- `/portal-webhook/<code>`: unsigned and wrong-signature payloads rejected;
  a correctly signed payload creates a `portal.lead` (verified in DB).
- `portal.connector` ORM create auto-seeds random `webhook_secret` and
  `xml_feed_token` per record (per-database isolation follows from one DB per
  tenant).

## [19.0.2.3] - historical
- Post-migration cleanup of orphaned DB-only kanban views referencing the
  removed pre-Odoo-17 `kanban_getcolor` helper (see
  `migrations/19.0.2.3/post-migrate.py`).

## [19.0.2.12] - historical
- Deletion of orphaned `property.details` kanban views referencing
  `kanban_getcolor` on upgraded databases (see
  `migrations/19.0.2.12/post-migrate.py`).
