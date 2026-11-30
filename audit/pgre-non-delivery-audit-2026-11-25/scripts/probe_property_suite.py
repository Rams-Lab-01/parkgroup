import sys, json, datetime as dt
sys.path.insert(0, r"C:\Parkgroup Data\odoo_mcp")
from dotenv import load_dotenv
load_dotenv(r"C:\Parkgroup Data\odoo_mcp\.env")
from pgre_client import OdooClient

c = OdooClient()
out = {"_meta": {"generated": dt.datetime.now().isoformat(timespec="seconds"),
                 "url": c.url, "db": c.db, "uid": c.uid, "read_only": True}}

def sc(m, d=None):
    return c.search_count(m, d or [])

def grp(m, f, d=None):
    return c.execute_kw(m, "read_group", [], {"domain": d or [], "fields": [f], "groupby": [f], "lazy": True})

mods = ["property.reservation", "property.reservation.charges", "property.contract", "spa.approval",
        "sales.commission", "sales.commission.line", "dp.broker.registration", "property.charges",
        "real.estate.property.charges", "property.type", "property.category", "property.vat",
        "property.utilities", "eoi.payment.wizard"]
out["models"] = {m: sc(m) for m in mods}
out["reservation"] = {"by_state": grp("property.reservation", "state"),
                      "created_last_30d": sc("property.reservation", [["create_date", ">=", "2026-10-26"]]),
                      "no_partner": sc("property.reservation", [["partner_id", "=", False]]),
                      "commission_status": grp("property.reservation", "commission_status")}
out["contract"] = {"by_state": grp("property.contract", "state"),
                   "with_reservation": sc("property.contract", [["reservation_id", "!=", False]]),
                   "without_reservation": sc("property.contract", [["reservation_id", "=", False]]),
                   "created_last_30d": sc("property.contract", [["create_date", ">=", "2026-10-26"]])}
out["spa_approval"] = {"by_status": grp("spa.approval", "status")}
out["broker"] = {"by_state": grp("dp.broker.registration", "state")}
out["charges"] = {"property_charge_configs": sc("real.estate.property.charges"),
                  "reservation_charge_lines": sc("property.reservation.charges"),
                  "reservation_charge_total": c.execute_kw("property.reservation.charges", "read_group", [],
                                                            {"domain": [], "fields": ["charges:sum"], "groupby": []})}
out["invoices"] = {"with_property_id": sc("account.move", [["property_id", "!=", False]]),
                   "property_out_invoice": sc("account.move", [["property_id", "!=", False], ["move_type", "=", "out_invoice"]])}
out["views"] = c.execute_kw("ir.ui.view", "search_read",
                            [[["name", "ilike", "reservation"]]],
                            {"fields": ["name", "model", "type"], "limit": 20})
out["units"] = {"total": sc("product.template", [["is_property", "=", True]]),
                "sale_ok": sc("product.template", [["is_property", "=", True], ["sale_ok", "=", True]]),
                "with_type": sc("product.template", [["is_property", "=", True], ["property_type_id", "!=", False]]),
                "with_bedrooms": sc("product.template", [["is_property", "=", True], ["bedrooms", ">", 0]])}

p = r"C:\Parkgroup Data\audit\pgre-non-delivery-audit-2026-11-25\evidence\property_suite_2026-11-25.json"
with open(p, "w", encoding="utf-8") as f:
    json.dump(out, f, indent=1, default=str)
print("saved", p)
print(json.dumps({k: out[k] for k in ["reservation", "contract", "spa_approval", "broker"]}, indent=1, default=str)[:900])
