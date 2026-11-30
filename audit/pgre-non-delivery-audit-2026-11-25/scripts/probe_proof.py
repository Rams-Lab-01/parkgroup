"""
PGRE non-delivery audit — PROOF capture (read-only).

Pulls representative row-level samples that evidence each failure category:
  gaps / undelivered / unfinished / defect-logic / unplanned / wrong-implementation
Writes evidence/proof_2026-11-25.json. No writes to the tenant.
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
from pgre_client import OdooClient  # noqa
c = OdooClient()

P: dict = {"_meta": {"generated": dt.datetime.now().isoformat(timespec="seconds"),
                     "url": c.url, "db": c.db, "uid": c.uid}}


def rows(model, dom, fields, limit=5, order=None):
    try:
        kw = {"domain": dom, "fields": fields, "limit": limit}
        if order:
            kw["order"] = order
        return c.search_read(model, [], ) if False else c.execute_kw(model, "search_read", [], kw)
    except Exception as e:
        return [f"ERR {str(e)[:160]}"] 


def cnt(model, dom=None):
    try:
        return c.search_count(model, dom or [])
    except Exception as e:
        return f"ERR {str(e)[:120]}"


# ---- GAPS / UNDELIVERED : required remediation models absent
req_models = ["escrow.allocation", "property.commission.line", "sgc.pgre.sync", "sync.exception",
              "sgc.sales.compliance.case", "sgc.compliance.case", "aml.screening.result",
              "sgc.wa_log", "kyc.application", "sgc.broker.application", "sale.contract.fee",
              "handover.checklist"]
mt = {}
for m in req_models:
    try:
        ids = c.search_ids("ir.model", [["model", "=", m]])
        mt[m] = "EXISTS" if ids else "ABSENT"
    except Exception as e:
        mt[m] = f"ERR {str(e)[:80]}"
P["gaps_required_models"] = mt

# ---- UNFINISHED : partial states
P["unfinished"] = {
    "companies_without_vat": [r.get("name") for r in rows("res.company", [["vat", "=", False]], ["name"], 20)],
    "companies_country": [{"name": r.get("name"), "country": (r.get("country_id") or [None])[0]}
                          for r in rows("res.company", [], ["name", "country_id"], 20)],
    "partners_no_trn": cnt("res.partner", [["customer_rank", ">", 0], ["vat", "=", False]]),
    "partners_with_trn": cnt("res.partner", [["customer_rank", ">", 0], ["vat", "!=", False]]),
    "company_locks": [{"name": r.get("name"), "fy": r.get("fiscalyear_lock_date"), "tax": r.get("tax_lock_date")}
                      for r in rows("res.company", [], ["name", "fiscalyear_lock_date", "tax_lock_date"], 20)],
    "bank_statement_lines": cnt("account.bank.statement.line"),
}

# ---- DEFECT LOGIC : samples that show the logic is wrong
P["defect_logic"] = {
    "bank_recon": {"statements": cnt("account.bank.statement"), "lines": cnt("account.bank.statement.line"),
                   "unreconciled_paid": cnt("account.payment", [["state", "=", "posted"], ["is_reconciled", "=", False]])},
    "future_dated_invoices": rows("account.move",
        [["move_type", "=", "out_invoice"], ["state", "=", "posted"], ["invoice_date", ">", dt.date.today().isoformat()]],
        ["name", "partner_id", "invoice_date", "amount_total", "amount_residual"], 6, "invoice_date desc"),
    "cancelled_moves_used": rows("account.move", [["state", "=", "cancel"], ["move_type", "=", "out_invoice"]],
        ["name", "partner_id", "amount_total", "date", "invoice_date"], 6, "date desc"),
    "duplicated_ref_invoices": rows("account.move",
        [["move_type", "=", "out_invoice"], ["duplicated_ref_ids", "!=", False]],
        ["name", "partner_id", "amount_total", "invoice_date", "ref"], 6, "invoice_date desc"),
    "loanline_no_partner": rows("loan.line", [["partner_id", "=", False]],
        ["name", "amount", "date", "payment_state"], 6, "date desc"),
    "refund_counts": {"out_refund": cnt("account.move", [["move_type", "=", "out_refund"]]),
                      "in_refund": cnt("account.move", [["move_type", "=", "in_refund"]])},
}

# ---- UNPLANNED : free-text / sprawl
P["unplanned"] = {
    "buyer_specific_payment_terms": rows("account.payment.term", [], ["name", "company_id"], 12, "id desc"),
    "payment_terms_total": cnt("account.payment.term"),
    "free_text_fee_lines": rows("loan.line", [["name", "ilike", "fee"]], ["name", "amount", "date"], 8, "date desc"),
    "journals_by_type": c.execute_kw("account.journal", "read_group", [],
        {"domain": [], "fields": ["type"], "groupby": ["type"], "lazy": True}),
    "bank_journals_sample": rows("account.journal", [["type", "=", "bank"]], ["name", "code", "company_id"], 12),
    "accounts_total": cnt("account.account"),
}

# ---- WRONG IMPLEMENTATION : VAT / country / config
P["wrong_implementation"] = {
    "tax_split": c.execute_kw("account.tax", "read_group", [],
        {"domain": [], "fields": ["amount"], "groupby": ["amount"], "lazy": True}),
    "company_country_us": [r.get("name") for r in rows("res.company", [], ["name", "country_id"], 20)
                           if (r.get("country_id") or [0])[0] == 233],
    "sale_orders": cnt("sale.order"),
    "crm_source_unmanaged": cnt("crm.lead", [["source_id", "=", False]]),
    "leads_total": cnt("crm.lead"),
}

print(json.dumps(P, indent=2, default=str))