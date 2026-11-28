# Modules on prod that are not in this repo

Snapshot of `/opt/odoo/deploy/sgc-rent-mt/addons` on prod (`sgc_mt_parkgroup`), 28 Nov 2026.
Every SGC module that is installed there is mirrored in `addons/`. The modules below are not, on purpose:
third-party code is not republished in this public repo (some of it is proprietary, e.g. `eh_ai`, OPL-1;
the exception is `om_access_manager` + `om_user_audit`, LGPL-3, added on the owner's request),
and the uninstalled SGC modules do not run. Get them from their vendors or from the server.

| Module | Version | Author | Licence | State on prod |
|---|---|---|---|---|
| `accounting_pdf_reports` | 1.1.1 | Odoo Mates, Odoo SA | LGPL-3 | installed |
| `community_enterprise_theme_lite_pr` | 19.0.1.0.0 | Beautiful Themes PR | LGPL-3 | installed |
| `eh_account_base` | 19.0.1.8.1 | ERP Heritage | LGPL-3 | installed |
| `eh_account_consolidation` | 19.0.1.3.0 | ERP Heritage | LGPL-3 | installed |
| `eh_account_dashboard_projects` | 19.0.1.0.0 | ERP Heritage | LGPL-3 | installed |
| `eh_account_dashboard` | 19.0.1.7.0 | ERP Heritage | LGPL-3 | installed |
| `eh_account_dynamic_reports_pro` | 19.0.1.1.13 | ERP Heritage | LGPL-3 | installed |
| `eh_account_dynamic_reports` | 19.0.1.8.5 | ERP Heritage | LGPL-3 | installed |
| `eh_account_fx_revaluation` | 19.0.1.7.0 | ERP Heritage | LGPL-3 | installed |
| `eh_ai_account` | 19.0.1.0.0 | ERP Heritage | OPL-1 | installed |
| `eh_ai` | 19.0.1.0.0 | ERP Heritage | OPL-1 | installed |
| `hr_payroll_community` | 19.0.1.0.1 | Cybrosys Techno Solutions | LGPL-3 | installed |
| `om_account_accountant` | 1.3.0 | Odoo Mates, Odoo SA | LGPL-3 | uninstalled |
| `om_account_asset` | 1.1.0 | Odoo Mates, Odoo SA | LGPL-3 | installed |
| `om_account_bank_statement_import` | 1.0.0 | Odoo Mates | LGPL-3 | installed |
| `om_account_budget` | 1.0.5 | Odoo Mates, Odoo SA | LGPL-3 | installed |
| `om_account_cash_forecast` | 1.0.1 | Odoo Mates | LGPL-3 | installed |
| `om_account_check_printing` | 1.1.0 | Odoo Mates | LGPL-3 | installed |
| `om_account_daily_reports` | 1.1.0 | Odoo Mates | LGPL-3 | installed |
| `om_account_followup` | 1.1.0 | Odoo Mates, Odoo S.A | LGPL-3 | installed |
| `om_account_reconcile` | 1.0.3 | Odoo Mates | LGPL-3 | installed |
| `om_currency_rate_update` | 1.0.0 | Odoo Mates | LGPL-3 | installed |
| `om_currency_revaluation` | 1.0.1 | Odoo Mates | LGPL-3 | installed |
| `om_fiscal_year` | 1.1.0 | Odoo Mates, Odoo SA | LGPL-3 | installed |
| `om_recurring_payments` | 1.1.0 | Odoo Mates | LGPL-3 | installed |
| `om_spreadsheet_account_asset` | 1.0.0 | Odoo Mates | LGPL-3 | installed |
| `om_spreadsheet_account_budget` | 1.0.0 | Odoo Mates | LGPL-3 | installed |
| `om_spreadsheet_account_followup` | 1.0.0 | Odoo Mates | LGPL-3 | installed |
| `om_spreadsheet_account` | 1.0.1 | Odoo Mates | LGPL-3 | installed |
| `partner_deduplicate_acl` | 19.0.1.0.0 | Tecnativa, Odoo Community Association (OCA) | AGPL-3 | installed |
| `partner_deduplicate_filter` | 19.0.1.0.0 | Tecnativa, Odoo Community Association (OCA) | AGPL-3 | installed |
| `partner_email_duplicate_warn` | 19.0.2.1.0 | Akretion,Odoo Community Association (OCA) | AGPL-3 | installed |
| `prt_report_attachment_preview` | 19.0.1.0.0 | Ivan Sokolov, Cetmix | LGPL-3 | installed |
| `report_xlsx` | 19.0.1.0.2 | ACSONE SA/NV,Creu Blanca,Odoo Community Assoc | AGPL-3 | installed |
| `sgc_brokerage_property_management` | 19.0.2.137 | SGC TECH AI | OPL-1 | uninstalled |
| `sgc_kartatap_crm` | 19.0.1.0.0 | SGC Tech AI | LGPL-3 | uninstalled |
| `sgc_partner_contracts` | 19.0.1.0.0 | SGC Tech AI | LGPL-3 | uninstalled |
