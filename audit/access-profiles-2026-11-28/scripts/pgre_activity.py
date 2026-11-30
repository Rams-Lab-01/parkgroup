"""READ-ONLY pull from PGRE (pgre.odoo.com): who works where.
Reads users, their groups, employees (department/job) and per-user activity over
the last 180 days: chatter messages by model, records created / last written by
model, open activities. search_read / read_group only, no writes.
Output: ../evidence/pgre_activity.json
"""
import json, os, sys
from datetime import datetime, timedelta

sys.path.insert(0, r"C:\Parkgroup Data\odoo_mcp")
for line in open(r"C:\Parkgroup Data\odoo_mcp\.env", encoding="utf-8"):
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())
from pgre_client import OdooClient

c = OdooClient(url=os.environ["PGRE_URL"], db=os.environ.get("PGRE_DB") or None,
               key=os.environ["PGRE_KEY"], login=os.environ["PGRE_LOGIN"], timeout=180)
since = (datetime.utcnow() - timedelta(days=180)).strftime("%Y-%m-%d")


def rg(model, domain, groupby):
    return c.execute_kw(model, "read_group", [domain, [groupby[0]], groupby], {"lazy": False})


users = c.search_read("res.users", [("share", "=", False)],
                      ["name", "login", "active", "groups_id", "login_date", "partner_id"], limit=500)
gids = sorted({g for u in users for g in u["groups_id"]})
groups = {g["id"]: g["full_name"] for g in c.search_read("res.groups", [("id", "in", gids)], ["full_name"])}
emps = c.search_read("hr.employee", [], ["name", "user_id", "department_id", "job_id", "job_title", "parent_id"], limit=500)

act = {}
for u in users:
    uid, pid = u["id"], u["partner_id"][0]
    a = act.setdefault(uid, {})
    for row in rg("mail.message", [("author_id", "=", pid), ("date", ">=", since), ("model", "!=", False)], ["model"]):
        a.setdefault(row["model"], {})["msgs"] = row["__count"]

KEY_MODELS = ["crm.lead", "sale.order", "account.move", "account.payment", "account.bank.statement.line",
              "res.partner", "purchase.order", "hr.expense", "project.task", "property.details",
              "sale.contract", "dp.pdc", "loan.line", "helpdesk.ticket", "documents.document"]
for m in KEY_MODELS:
    for f, key in (("create_uid", "created"), ("write_uid", "written")):
        try:
            rows = rg(m, [(f.replace("_uid", "_date"), ">=", since)], [f])
        except Exception as e:  # model not installed on PGRE
            print("skip", m, str(e)[:80], file=sys.stderr)
            break
        for row in rows:
            if row[f]:
                act.setdefault(row[f][0], {}).setdefault(m, {})[key] = row["__count"]
for row in rg("mail.activity", [], ["user_id"]):
    if row["user_id"]:
        act.setdefault(row["user_id"][0], {}).setdefault("_open_activities", {})["n"] = row["__count"]

out = {
    "since": since,
    "users": [{
        "id": u["id"], "name": u["name"], "login": u["login"], "active": u["active"],
        "last_login": str(u["login_date"] or "")[:10],
        "groups": sorted(groups.get(g, str(g)) for g in u["groups_id"]),
        "employee": [{"dept": (e["department_id"] or [0, ""])[1], "job": e["job_title"] or (e["job_id"] or [0, ""])[1],
                      "manager": (e["parent_id"] or [0, ""])[1]} for e in emps if e["user_id"] and e["user_id"][0] == u["id"]],
        "activity": act.get(u["id"], {}),
    } for u in users],
    "employees_without_user": [{"name": e["name"], "dept": (e["department_id"] or [0, ""])[1],
                                "job": e["job_title"] or (e["job_id"] or [0, ""])[1]} for e in emps if not e["user_id"]],
}
os.makedirs(os.path.join(os.path.dirname(__file__), "..", "evidence"), exist_ok=True)
path = os.path.join(os.path.dirname(__file__), "..", "evidence", "pgre_activity.json")
json.dump(out, open(path, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
print("users", len(users), "employees", len(emps), "->", os.path.abspath(path))
