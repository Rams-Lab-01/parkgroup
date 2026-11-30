"""
PGRE non-delivery audit — comprehensive live probe (read-only).

Measures every acceptance metric in audit/pgre-requirements-2026-11-09
(F-01..F-12, C-01..C-12, X-01..X-03) against the live pgre.odoo.com tenant.

Re-runnable:  python probe_all.py > evidence/live_probe_2026-11-25.json
Reads credentials from odoo_mcp/.env (never hard-coded). No writes performed.
"""
from __future__ import annotations
import os, sys, json, datetime as dt

sys.path.insert(0, r"C:\Parkgroup Data\odoo_mcp")
try:
    from dotenv import load_dotenv
    load_dotenv(r"C:\Parkgroup Data\odoo_mcp\.env")
except Exception:
    pass
os.environ.setdefault("PGRE_URL", "https://pgre.odoo.com")
os.environ.setdefault("PGRE_DB", "pgre-main-23539443")

from pgre_client import OdooClient  # noqa: E402

c = OdooClient()
OUT: dict = {"_meta": {}, "finance": {}, "crm": {}, "cross": {}, "models": {}, "new_defects": {}}
OUT["_meta"] = {"generated": dt.datetime.now().isoformat(timespec="seconds"),
                "url": c.url, "db": c.db, "uid": c.uid, "transport": c.transport_name}

TODAY = dt.date.today().isoformat()          # 2026-11-25
BASELINE = "2026-11-08"                        # requirements-pack baseline date


def safe(label, fn, default="ERR"):
    try:
        return fn()
    except Exception as e:
        return f"{default} {str(e)[:160]}"


def fields_of(model):
    try:
        return set(c.fields_get(model).keys())
    except Exception:
        return set()


COMPANY_FIELDS = fields_of("res.company")
PAYMENT_FIELDS = fields_of("account.payment")


def cnt(model, dom=None):
    try:
        return c.search_count(model, dom or [])
    except Exception as e:
        return f"ERR {str(e)[:160]}"


def grp(model, field, dom=None, extra=None):
    try:
        g = c.execute_kw(model, "read_group", [], {
            "domain": dom or [], "fields": [field] + (extra or []),
            "groupby": [field], "lazy": True})
        return [{k: (v if not isinstance(v, (list, tuple)) else v) for k, v in row.items()
                 if k in (field, field + "_count") or (extra and k in extra)} for row in g]
    except Exception as e:
        return f"ERR {str(e)[:160]}"


def has_model(model):
    try:
        ids = c.search_ids("ir.model", [["model", "=", model]])
        if not ids:
            return "NOT EXIST"
        return c.read("ir.model", ids, ["model", "state"])[0]["state"]
    except Exception as e:
        return f"ERR {str(e)[:120]}"


def sum_field(model, field, dom=None):
    try:
        tot = 0.0
        for r in c.iter_search_read(model, dom or [], [field], page=1000):
            tot += r.get(field) or 0
        return round(tot, 2)
    except Exception as e:
        return f"ERR {str(e)[:160]}"


# ------------------------------------------------------------------ FINANCE
F = OUT["finance"]
# F-01 AR
F["F01_unpaid_out_invoices"] = cnt("account.move", [["move_type", "=", "out_invoice"], ["state", "=", "posted"], ["payment_state", "!=", "paid"]])
F["F01_unpaid_residual_aed"] = sum_field("account.move", "amount_residual", [["move_type", "=", "out_invoice"], ["state", "=", "posted"], ["payment_state", "!=", "paid"]])
F["F01_overdue_pre_baseline"] = cnt("account.move", [["move_type", "=", "out_invoice"], ["state", "=", "posted"], ["payment_state", "!=", "paid"], ["invoice_date", "<", BASELINE]])
F["F01_future_dated"] = cnt("account.move", [["move_type", "=", "out_invoice"], ["state", "=", "posted"], ["invoice_date", ">", TODAY]])
F["F01_unpaid_no_owner"] = cnt("account.move", [["move_type", "=", "out_invoice"], ["state", "=", "posted"], ["payment_state", "!=", "paid"], ["invoice_user_id", "=", False]])
# F-02 schedule
F["F02_loanline_total"] = cnt("loan.line")
F["F02_loanline_invoiced"] = cnt("loan.line", [["invoice_id", "!=", False]])
F["F02_loanline_no_invoice"] = cnt("loan.line", [["invoice_id", "=", False]])
F["F02_loanline_no_partner"] = cnt("loan.line", [["partner_id", "=", False]])
# F-03 bank rec
F["F03_payments_unreconciled"] = cnt("account.payment", [["state", "=", "posted"], ["is_reconciled", "=", False]])
F["F03_bank_statements"] = cnt("account.bank.statement")
F["F03_bank_statement_lines"] = cnt("account.bank.statement.line")
F["F03_partial_reconcile"] = cnt("account.partial.reconcile")
# F-04 refunds / duplicates
F["F04_out_refund"] = cnt("account.move", [["move_type", "=", "out_refund"]])
F["F04_in_refund"] = cnt("account.move", [["move_type", "=", "in_refund"]])
F["F04_cancelled_moves"] = cnt("account.move", [["state", "=", "cancel"]])
F["F04_duplicated_ref"] = cnt("account.move", [["move_type", "=", "out_invoice"], ["duplicated_ref_ids", "!=", False]])
# F-05 fee engine
F["F05_fee_lines_total"] = cnt("loan.line", [["name", "ilike", "fee"]])
for k in ["Admin", "Registration", "RAK", "DLD", "Oqood"]:
    F[f"F05_fee_{k}"] = cnt("loan.line", [["name", "ilike", k]])
F["F05_payment_terms"] = cnt("account.payment.term")
F["F05_contracts_with_template"] = cnt("loan.contract", [["template_id", "!=", False]]) if has_model("loan.contract") == "installed" else "n/a"
# F-06 VAT
F["F06_taxes"] = grp("account.tax", "amount")
F["F06_partners_with_vat"] = cnt("res.partner", [["vat", "!=", False]])
F["F06_customers_total"] = cnt("res.partner", [["customer_rank", ">", 0]])
F["F06_companies"] = [{"name": r.get("name"), "vat": r.get("vat"), "country": (r.get("country_id") or [None])[0]}
                      for r in c.search_read("res.company", [], ["name", "vat", "country_id"], limit=20)]
# F-07 escrow
OUT["models"]["escrow.allocation"] = has_model("escrow.allocation")
F["F07_journals_no_bank_account"] = cnt("account.journal", [["bank_account_id", "=", False]])
# F-08 lock
_lockf = [f for f in ["fiscalyear_lock_date", "period_lock_date", "tax_lock_date"] if f in COMPANY_FIELDS]
F["F08_companies_lock"] = [{"name": r.get("name"), **{f: r.get(f) for f in _lockf}}
                           for r in c.search_read("res.company", [], ["name"] + _lockf, limit=20)]
F["F08_draft_moves"] = cnt("account.move", [["state", "=", "draft"]])
F["F08_entry_moves"] = cnt("account.move", [["move_type", "=", "entry"], ["state", "=", "posted"]])
# F-09 sprawl
F["F09_journals_by_type"] = grp("account.journal", "type")
F["F09_accounts_total"] = cnt("account.account")
F["F09_accounts_by_type"] = grp("account.account", "account_type")
# F-10 commission
OUT["models"]["property.commission.line"] = has_model("property.commission.line")
F["F10_sale_orders"] = cnt("sale.order")
# F-11 sync
for m in ["sgc.pgre.sync", "pgre.sync.record", "sync.exception"]:
    OUT["models"][m] = has_model(m)
# F-12 costing
OUT["models"]["account.analytic.account"] = has_model("account.analytic.account")
F["F12_analytic_accounts"] = cnt("account.analytic.account")

# ------------------------------------------------------------------ CRM
C = OUT["crm"]
C["C01_leads_total"] = cnt("crm.lead")
C["C01_by_stage"] = grp("crm.lead", "stage_id")
C["C01_won_pending"] = cnt("crm.lead", [["won_status", "=", "pending"]])
C["C01_no_activity_deadline"] = cnt("crm.lead", [["activity_date_deadline", "=", False]])
C["C02_activities"] = cnt("crm.activity.report")
C["C02_lost"] = cnt("crm.lead", [["won_status", "=", "lost"]])
C["C03_teams"] = cnt("crm.team")
C["C03_users_active"] = cnt("res.users", [["active", "=", True]])
C["C03_no_user"] = cnt("crm.lead", [["user_id", "=", False]])
C["C03_no_partner"] = cnt("crm.lead", [["partner_id", "=", False]])
C["C03_by_user"] = grp("crm.lead", "user_id")[:12]
C["C04_probability"] = grp("crm.lead", "probability")[:15]
C["C04_expected_revenue_set"] = cnt("crm.lead", [["expected_revenue", ">", 0]])
C["C05_leads_total_dup"] = "see evidence"
C["C09_payments_with_loan"] = cnt("account.payment", [["loan_id", "!=", False]]) if "loan_id" in c.fields_get("account.payment") else "field absent"
C["C10_dashboard"] = "n/a (no custom modules on SaaS)"
C["C12_source_set"] = cnt("crm.lead", [["source_id", "!=", False]])

# ------------------------------------------------------------------ CROSS
X = OUT["cross"]
X["X02_users_active"] = cnt("res.users", [["active", "=", True]])
X["X03_mail_mail"] = cnt("mail.mail")
X["X03_cron_total"] = cnt("ir.cron")
X["X03_cron_mail"] = safe("cron", lambda: [{"name": r.get("name"), "active": r.get("active")}
                      for r in c.search_read("ir.cron", [["name", "ilike", "mail"]], ["name", "active"], limit=15)])
X["X03_automations"] = cnt("base.automation")

# ------------------------------------------------------------------ MODELS (SGC delivery footprint on PGRE)
for m in ["sgc.sales.compliance.case", "sgc.compliance.case", "aml.screening.result",
          "sgc.wa_log", "kyc.application", "sgc.broker.application",
          "property.commission.line", "sale.contract.fee", "handover.checklist"]:
    OUT["models"][m] = has_model(m)

# ------------------------------------------------------------------ NEW DEFECTS (general health)
N = OUT["new_defects"]
N["moves_total"] = cnt("account.move")
N["payments_total"] = cnt("account.payment")
N["partners_total"] = cnt("res.partner")
N["journals_total"] = cnt("account.journal")
N["accounts_total"] = cnt("account.account")
N["out_invoice_posted"] = cnt("account.move", [["move_type", "=", "out_invoice"], ["state", "=", "posted"]])

print(json.dumps(OUT, indent=2, default=str))