"""Export all fee invoices from production (Admin/Registration/RAK/Oqood/DLD).
Output: data/fee_invoices.csv (unit_ref, fee_type, amount, tax_name, company, invoice_name)
"""
import sys, csv, re
sys.path.insert(0, r"C:\Parkgroup Data\odoo_mcp")
from dotenv import load_dotenv
load_dotenv(r"C:\Parkgroup Data\odoo_mcp\.env")
from pgre_client import OdooClient
c = OdooClient()

KINDS = ["Admin Fee","Registration Fee","RAK Fee","Rak Fee","Oqood Charges","Oqood","DLD"]
invs = c.search_read("account.move", [("move_type","=","out_invoice"),("state","=","posted"),
        "|","|","|","|",("invoice_line_ids.name","ilike","%Admin Fee%"),
        ("invoice_line_ids.name","ilike","%Registration Fee%"),
        ("invoice_line_ids.name","ilike","%RAK Fee%"),
        ("invoice_line_ids.name","ilike","%Rak Fee%"),
        ("invoice_line_ids.name","ilike","%Oqood%"),],
    ["id","name","ref","journal_id","company_id","amount_total","invoice_line_ids"], limit=0)
print("production fee invoices:", len(invs))
out=[]
for m in invs:
    ls = c.search_read("account.move.line",[("move_id","=",m["id"]),("display_type","=","product")],
                       ["name","account_id","tax_ids","price_unit"], limit=0)
    for l in ls:
        nm=l["name"] or ""
        kind=None
        for k in ("Admin Fee","Registration Fee","RAK Fee","Rak Fee","Oqood Charges","Oqood","DLD"):
            if k.lower() in nm.lower(): kind=k; break
        if not kind: continue
        unit=re.search(r'OC/\d{4}/(\d+)', nm)
        tax = l["tax_ids"][:1]
        out.append(dict(unit_ref=(unit.group(0) if unit else ""), fee_type=kind, amount=l["price_unit"],
                        tax_id=(tax[0] if tax else ""), company=(m["company_id"] or ['',''])[1], inv=m["name"]))
p=r"C:\Parkgroup Data\odoo_mcp\data\fee_invoices.csv"
with open(p,"w",newline="",encoding="utf-8") as fh:
    w=csv.DictWriter(fh,fieldnames=["unit_ref","fee_type","amount","tax_id","company","inv"]); w.writeheader(); w.writerows(out)
from collections import Counter
print("wrote",p,len(out))
print("by type:", Counter(o["fee_type"] for o in out))
print("by company:", Counter(o["company"] for o in out))
print("tax ids:", Counter(o["tax_id"] for o in out))
for o in out[:8]: print("  ",o)
