"""Move each project, with its units, sale contracts, escrow allocations, cost budget, PDC cheques and CRM leads,
into the company that owns it (property.project.legal_company_id), as PGRE keeps them.

Runs in `odoo shell` (env in scope). Rolls back unless COMMIT=1. Prints OUT lines; writes <PGNUM_OUT>/move_report.json.
Accounting documents (invoices, receipts, entries) are NOT moved: a posted document cannot change company.
Checks: every write goes through the ORM (company consistency checks run), every moved contract reads cleanly,
and what a sales user restricted to company 1 sees before / after / after being given the owning companies.
"""
import json
import os

COMMIT = os.environ.get("COMMIT") == "1"
OUT = os.environ.get("PGNUM_OUT", "/mnt/out")
cr = env.cr  # noqa: F821
su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids,  # noqa: F821
                           "tracking_disable": True, "mail_notrack": True})
report = {"moved": {}, "errors": [], "visibility": {}, "read_errors": [], "granted": []}
GRANT = [l for l in os.environ.get("GRANT_LOGINS", "").split(",") if l]   # users to give the owning companies


def out(*a):
    print("OUT", *a, flush=True)


def visible(user, companies):
    e = su(user=user, su=False, context=dict(su.context, allowed_company_ids=companies))
    seen = {}
    for m in ("property.details", "sale.contract", "crm.lead"):
        try:
            seen[m] = e[m].search_count([])
        except Exception:  # noqa: BLE001 - no access to the model at all
            seen[m] = "no access"
    return seen


# every internal user who can only open company 1 (the RMs, sales and admin staff)
company1_users = su["res.users"].search([("share", "=", False), ("id", ">", 2)]).filtered(
    lambda u: u.company_ids.ids == [1])
for u in company1_users:
    report["visibility"].setdefault(u.login, {})["before"] = visible(u, [1])

projects = su["property.project"].search([("legal_company_id", "!=", False)])   # re-runs pick up what is left
for project in projects:
    owner = project.legal_company_id
    units = su["property.details"].search([("project_id", "=", project.id)])
    contracts = su["sale.contract"].search([("property_id", "in", units.ids)])
    groups = [
        ("property.project", project),
        ("property.details", units),
        ("sale.contract", contracts),
        ("escrow.allocation", su["escrow.allocation"].search(["|", ("project_id", "=", project.id), ("contract_id", "in", contracts.ids)])),
        ("project.cost.budget", su["project.cost.budget"].search([("project_id", "=", project.id)])),
        ("sgc.pdc.cheque", su["sgc.pdc.cheque"].search(["|", ("property_id", "in", units.ids), ("sale_contract_id", "in", contracts.ids)])),
        ("crm.lead", su["crm.lead"].with_context(active_test=False).search([("property_id", "in", units.ids)])),
    ]
    for model, recs in groups:
        recs = recs.filtered(lambda r: r.company_id != owner)
        if not recs:
            continue
        try:
            with cr.savepoint():
                vals = {"company_id": owner.id}
                if model == "crm.lead":   # a lead's team and salesperson must be allowed in the lead's company
                    recs.filtered(lambda l: l.team_id.company_id and l.team_id.company_id != owner).write({"team_id": False})
                    for user in recs.user_id.filtered(lambda u: owner not in u.company_ids):
                        user.write({"company_ids": [(4, owner.id)]})   # owner decision 30 Nov: leads follow PGRE
                        report["granted"].append({"user": user.login, "company": owner.name, "why": "salesperson of its leads"})
                recs.write(vals)
                su.flush_all()
            report["moved"].setdefault(project.name, {})[model] = len(recs)
        except Exception as exc:  # noqa: BLE001
            su.invalidate_all()
            report["errors"].append({"project": project.name, "model": model, "count": len(recs),
                                     "error": str(exc).splitlines()[0][:300]})
    out(project.name, "->", owner.name, report["moved"].get(project.name))

for user in su["res.users"].search([("login", "in", GRANT)]):   # owner decision 30 Nov: Sarmad + Hussam
    missing = projects.legal_company_id - user.company_ids
    if missing:
        user.write({"company_ids": [(4, c.id) for c in missing]})
        report["granted"] += [{"user": user.login, "company": c.name, "why": "keeps seeing every project"} for c in missing]
for c in su["sale.contract"].search([]):
    try:
        c.read([f for f, fld in c._fields.items() if fld.type not in ("binary",)])
    except Exception as exc:  # noqa: BLE001
        report["read_errors"].append({"contract": c.display_name, "error": str(exc).splitlines()[0][:200]})

owners = projects.legal_company_id
for u in company1_users:
    report["visibility"][u.login]["after"] = visible(u, [1])
    had = u.company_ids
    u.write({"company_ids": [(4, c.id) for c in owners]})     # measured, then put back exactly as it was
    report["visibility"][u.login]["after + owning companies"] = visible(u, [1] + (owners - su["res.company"].browse(1)).ids)
    u.write({"company_ids": [(6, 0, had.ids)]})
out("errors", len(report["errors"]), "read errors", len(report["read_errors"]), "access granted", len(report["granted"]))
out("company-1 users checked", len(company1_users))
os.makedirs(OUT, exist_ok=True)
json.dump(report, open(f"{OUT}/move_report.json", "w"), indent=1, default=str)
if COMMIT:
    cr.commit()
    out("COMMITTED")
else:
    cr.rollback()
    out("ROLLED BACK")
