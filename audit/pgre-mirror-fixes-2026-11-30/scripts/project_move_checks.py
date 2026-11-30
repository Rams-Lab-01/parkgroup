"""Functional checks after project_company_move.py (clone only; always rolls back).
Billing: one installment and one fee invoice per moved project land in the owning company and post.
Reports: escrow statement, project summary, installment plan and statement of account render.
Dashboard: unit totals with only company 1 selected vs every company selected."""
import json
import os

cr = env.cr  # noqa: F821
su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids})  # noqa: F821
res = {"billing": [], "reports": [], "dashboard": {}}
projects = su["property.project"].search([("legal_company_id", "!=", False)])


def attempt(kind, target, fn):
    try:
        with cr.savepoint(flush=True):
            detail = fn()
            res[kind].append({"target": target, "ok": True, "detail": detail})
            raise RuntimeError("rollback")
    except RuntimeError as exc:
        if str(exc) != "rollback":
            res[kind].append({"target": target, "ok": False, "detail": str(exc)[:200]})
    except Exception as exc:  # noqa: BLE001
        su.invalidate_all()
        res[kind].append({"target": target, "ok": False, "detail": str(exc).splitlines()[0][:200]})


for p in projects:
    contracts = su["sale.contract"].search([("property_id.project_id", "=", p.id), ("state", "not in", ("cancel", "draft"))])
    line = su["sale.contract.installment"].search([("contract_id", "in", contracts.ids), ("invoice_id", "=", False)],
                                                   order="due_date", limit=1) if contracts else None
    if line:
        def inst(line=line):
            before = set(line.contract_id.invoice_ids.ids) if "invoice_ids" in line.contract_id._fields else set()
            line._generate_invoices(post=True)
            inv = line.invoice_id or su["account.move"].search([("sold_id", "=", line.contract_id.id)], order="id desc", limit=1)
            return {"invoice": inv.name, "company": inv.company_id.name, "state": inv.state,
                    "owner": p.legal_company_id.name, "same": inv.company_id == p.legal_company_id}
        attempt("billing", f"{p.name} installment", inst)
    fee = su["sale.contract.fee"].search([("contract_id", "in", contracts.ids), ("invoice_id", "=", False)], limit=1) \
        if contracts and "sale.contract.fee" in su else None
    if fee:
        def fee_inv(fee=fee):
            fee._generate_invoices()
            return {"invoice": fee.invoice_id.name, "company": fee.invoice_id.company_id.name,
                    "state": fee.invoice_id.state, "same": fee.invoice_id.company_id == p.legal_company_id}
        attempt("billing", f"{p.name} fee", fee_inv)
    for xmlid, recs in (("sgc_escrow.action_report_escrow_project_statement", p),
                        ("sgc_offplan_rental_property_management.action_report_project_summary", p),
                        ("sgc_offplan_rental_property_management.action_report_sale_contract_installment_plan", contracts[:1]),
                        ("sgc_offplan_rental_property_management.action_report_statement_of_account", contracts[:1])):
        if not recs:
            continue
        def render(xmlid=xmlid, recs=recs):
            html, _ = su["ir.actions.report"]._render_qweb_html(xmlid, recs.ids)
            return f"{len(html)} bytes"
        attempt("reports", f"{p.name} {xmlid.split('.')[-1]}", render)

for label, cids in (("company 1 only", [1]), ("all companies", su.context["allowed_company_ids"])):
    stats = su["property.details"].with_context(allowed_company_ids=cids).get_property_stats()
    res["dashboard"][label] = {k: v for k, v in stats.items() if isinstance(v, (int, float))} if isinstance(stats, dict) else str(stats)[:200]
print("OUT", json.dumps(res, default=str))
cr.rollback()
