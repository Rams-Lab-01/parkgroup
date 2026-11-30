"""Extract commission PAYMENT data per unit from the workbooks.
Output: data/comm_payments.csv  (project, unit, ext_paid_amount, ext_paid_status, rm_paid, hos_paid, tl_paid, paid_amount, payable)
"""
import openpyxl, csv, re, sys
for s in ("stdout","stderr"):
    st=getattr(sys,s,None)
    if st and hasattr(st,"reconfigure"):
        try: st.reconfigure(encoding="utf-8", errors="replace")
        except Exception: pass

def load(path, sheet):
    wb=openpyxl.load_workbook(path, read_only=True, data_only=True)
    if sheet not in wb.sheetnames:
        wb.close(); return ([],[])
    ws=wb[sheet]; rows=[r for r in ws.iter_rows(values_only=True)]
    wb.close()
    TOK = ("unit","unit no.","unit no","s.no","s.no.","sn","sale price","unit price","broker name",
           "broker company","rate","commission paid","commission invoiced","payment status","sold value",
           "total amount","payment","payable","rm name","broker name as per rf","external broker")
    best=-1; hi=0
    for i,r in enumerate(rows[:15]):
        sc=0
        for c in r:
            if not isinstance(c,str): continue
            cl=c.strip().lower()
            if cl in TOK or "commission" in cl or "broker" in cl:
                sc+=1
        if sc>best: best=sc; hi=i
    # ensure the chosen header actually has a unit column
    def _has_unit(row):
        return any(isinstance(x,str) and x.strip().lower().startswith(("unit","unit no")) for x in row)
    if not _has_unit(rows[hi]):
        for i,r in enumerate(rows[:15]):
            if _has_unit(r): hi=i; break
    hdr=[(str(c).strip().lower() if c not in (None,"") else "") for c in rows[hi]]
    data=[r for r in rows[hi+1:] if any(c not in (None,"") for c in r)]
    return (hdr, data)
def col(hdr,*names):
    for n in names:
        nl=n.lower()
        for i,h in enumerate(hdr):
            if nl==h: return i
    for n in names:
        nl=n.lower()
        for i,h in enumerate(hdr):
            if nl in h: return i
    return None
def num(r,i):
    if i is None or i>=len(r): return None
    v=r[i]
    if isinstance(v,(int,float)): return float(v)
    if isinstance(v,str):
        m=re.sub(r"[^\d.\-]","",v)
        try: return float(m) if m and m not in ("-",".") else None
        except: return None
    return None
def txt(r,i):
    if i is None or i>=len(r): return ""
    v=r[i]; return str(v).strip() if v not in (None,"") else ""

recs={}
def ingest(project, hdr, data, unit_cols, paid_cols, status_cols, rm_cols, hos_cols, tl_cols, totalpaid_cols, payable_cols, invoice_date_cols=()):
    iu=col(hdr,*unit_cols); ip=col(hdr,*paid_cols); ist=col(hdr,*status_cols)
    irm=col(hdr,*rm_cols); ihos=col(hdr,*hos_cols); itl=col(hdr,*tl_cols)
    itp=col(hdr,*totalpaid_cols); ipay=col(hdr,*payable_cols); iid=col(hdr,*invoice_date_cols)
    for r in data:
        u=re.sub(r"(?i)^unit\s*","",txt(r,iu)).strip()
        if not u: continue
        rec=recs.setdefault((project,u), dict(project=project,unit=u,ext_paid=None,ext_status="",rm_paid=None,hos_paid=None,tl_paid=None,total_paid=None,payable=None,inv_date=""))
        rec["ext_paid"]=num(r,ip) or rec["ext_paid"]
        rec["ext_status"]=txt(r,ist) or rec["ext_status"]
        rec["rm_paid"]=num(r,irm) or rec["rm_paid"]
        rec["hos_paid"]=num(r,ihos) or rec["hos_paid"]
        rec["tl_paid"]=num(r,itl) or rec["tl_paid"]
        rec["total_paid"]=num(r,itp) or rec["total_paid"]
        rec["payable"]=num(r,ipay) or rec["payable"]
        rec["inv_date"]=txt(r,iid) or rec["inv_date"]

ingest("PBR1", *load(r"C:\Parkgroup Data\PBR1 Sales.xlsx","PBR1 Commission"),
    ("unit",), ("commission paid",), (), (), (), (), ("commission invoiced",), (), ())
ingest("PBR2", *load(r"C:\Parkgroup Data\PBR2 Sales.xlsx","PBR2"),
    ("unit no",), ("commission paid",), (), (), (), (), ("commission invoiced",), (), ())
ingest("PGV", *load(r"C:\Parkgroup Data\PGV Sales.xlsx","Commission"),
    ("unit",), ("payment",), ("payment status",), ("rm-paid",), ("hos-paid",), ("tl-paid",), ("total paid",), ("payable",))
ingest("PRY", *load(r"C:\Parkgroup Data\PRY-Sales Sheet.xlsx"," Commission"),
    ("unit",), ("payment",), ("payment status",), ("rm-paid",), ("hos-paid",), ("tl-paid",), ("total paid",), ("payable",))
ingest("PRY", *load(r"C:\Parkgroup Data\PRY-Sales Sheet.xlsx","External Commission"),
    ("unit",), (), ("payment status",), (), (), (), (), (), ("invoice date",))

p=r"C:\Parkgroup Data\odoo_mcp\data\comm_payments.csv"
with open(p,"w",newline="",encoding="utf-8") as fh:
    w=csv.DictWriter(fh, fieldnames=["project","unit","ext_paid","ext_status","rm_paid","hos_paid","tl_paid","total_paid","payable","inv_date"]); w.writeheader()
    for r in sorted(recs.values(), key=lambda x:(x["project"],x["unit"])): w.writerow(r)
print("wrote", p, len(recs), "units")
from collections import Counter
for proj in ("PBR1","PBR2","PGV","PRY"):
    rs=[r for r in recs.values() if r["project"]==proj]
    withpaid=sum(1 for r in rs if (r["ext_paid"] or 0)>0 or (r["total_paid"] or 0)>0)
    withstatus=sum(1 for r in rs if r["ext_status"])
    print(f"  {proj}: units={len(rs)} with_paid_amount={withpaid} with_status={withstatus} statuses={Counter(r['ext_status'] for r in rs if r['ext_status'])}")
