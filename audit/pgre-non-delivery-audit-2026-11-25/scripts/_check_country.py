import os, sys
sys.path.insert(0, r"C:\Parkgroup Data\odoo_mcp")
try:
    from dotenv import load_dotenv; load_dotenv(r"C:\Parkgroup Data\odoo_mcp\.env")
except Exception: pass
os.environ.setdefault("PGRE_URL","https://pgre.odoo.com"); os.environ.setdefault("PGRE_DB","pgre-main-23539443")
from pgre_client import OdooClient
c = OdooClient()
rows = c.search_read("res.company", [], ["name","country_id","vat"])
for r in rows:
    print(r["name"], "| country_id=", r["country_id"], "| vat=", bool(r["vat"]))
# also resolve country 2 and 233 names
for cid in (2, 233):
    try:
        rec = c.read("res.country", [cid], ["name","code"])
        print("country", cid, "=>", rec)
    except Exception as e:
        print("country", cid, "ERR", str(e)[:100])