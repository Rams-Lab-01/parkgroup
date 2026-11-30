# Live snapshot — pgre.odoo.com 2026-11-09 (read-only)

- Instance: https://pgre.odoo.com, DB pgre-main-23539443, Odoo 18.0+e, uid 77 Renbran, transport jsonrpc
- Doctor: READY — see odoo_mcp/doctor.py output recorded in session 2026-11-09
- Modules: crm, sale_management, account, l10n_ae installed; crm.opportunity / loan.contract NOT EXIST (custom PGRE models are loan.line, crm.lead extensions)
- Finance: account.move 15,693 (out_invoice posted 5,742, in_invoice 582, entry 8,584, refunds 0), account.payment 3,618 (paid 3,491, is_reconciled False 284), account.journal 219, account.account 1,567, account.tax 163, res.partner 1,170 (customers 465, VAT 30 total / 1 customer), res.company 7 (all vat False), 236 future-dated out_invoices, unpaid residual AED 36,587,914.54 (1,382 invoices)
- CRM: crm.lead 428 (New 202, EOI 1, Sales Offer 0, Reservation 2, SPA 223, Oqood 0), won_status pending 428, activity_date_deadline empty 428, crm.team 1 (Sales, [Admin]), res.users 15 active, Cristine 105 leads, no-user 5, no-partner 10, loan.line 54,921 (invoiced 5,625, no invoice 49,296, fee 685)
- Bank: account.bank.statement 4, lines 1; account.partial.reconcile 7,898
- Reproduce: $env:PGRE_* from odoo_mcp/.env; python scripts/probe_pgre_finance_crm.py / probe2.py / probe3.py
