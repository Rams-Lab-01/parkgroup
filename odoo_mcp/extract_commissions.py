"""Extract per-unit commission data from the sales workbooks (read-only).

Sources:
  PBR1 Sales.xlsx  'PBR1 Commission'      (Unit, Broker Name, Rate, RM Name, RM@0.5%, HOS@0.3%, TL@0.2%, Payment Status)
  PBR2 Sales.xlsx  'PBR2'                 (Unit No., Broker Company, BROKER NAME As Per RF, Commission Paid/Invoiced)
  PGV Sales.xlsx   'Commission'           (Unit, Broker Name, Rate, RM Name, RM@0.5%, HOS@0.3%, TL@0.2%)
  PRY-Sales.xlsx   ' Commission'          (same as PBR1 commission)
  PRY-Sales.xlsx   'External Commission'  (Unit, Commission %, External Broker, Payment Status, RM, RM Commission)
Output: data/commissions.csv
"""
import openpyxl, csv, re, sys
for s in ("stdout","stderr"):
    st=getattr(sys,s,None)
    if st and hasattr(st,"reconfigure"):
        try: st.reconfigure(encoding="utf-8", errors="replace")
        except Exception: pass

def header(rows, scan=14):
    hi=0; bn=-1
    for i,r in enumerate(rows[:scan]):
        n=sum(1 for c in r if c not in (None,""))
        if n>bn: bn=n; hi=i
    return hi

def sheet_rows(path, sheet):
    wb=openpyxl.load_workbook(path, read_only=True, data_only=True)
    if sheet not in wb.sheetnames:
        wb.close(); return [], []
    ws=wb[sheet]; rows=[r for r in ws.iter_rows(values_only=True)]
    wb.close()
    if not rows: return [], []
    hi=header(rows)
    hdr=[str(c).strip() if c not in (None,"") else "" for c in rows[hi]]
    data=[r for r in rows[hi+1:] if any(c not in (None,"") for c in r)]
    return hdr, data

def find(hdr, *names):
    norm = [(h or "").strip().lower() for h in hdr]
    for n in names:
        nl = n.strip().lower()
        for i, h in enumerate(norm):
            if h == nl:
                return i
    for n in names:
        nl = n.strip().lower()
        for i, h in enumerate(norm):
            if nl in h:
                return i
    return None

def g(r,i):
    if i is None or i>=len(r): return None
    v=r[i]
    return None if v in (None,"") else v

out=[]
def add(project, unit, broker, rate, rm, hos, tl, status, invdate=None, note=""):
    if unit is None: return
    u=re.sub(r"(?i)^unit\s*", "", str(unit)).strip()
    out.append(dict(project=project, unit=u, broker=(str(broker).strip() if broker else ""),
                    ext_rate=rate, rm=(str(rm).strip() if rm else ""), hos=hos, tl=tl,
                    status=(str(status).strip() if status else ""), note=note))

# PBR1
h,d = sheet_rows(r"C:\Parkgroup Data\PBR1 Sales.xlsx","PBR1 Commission")
iu=find(h,"UNIT"); ib=find(h,"BROKER COMPANY"); ibn=find(h,"BROKER NAME As per RF","BROKER NAME")
ir=find(h,"Rate"); irm=find(h,"RM NAME"); ist=find(h,"Payment Status")
for r in d: add("PBR1", g(r,iu), g(r,ib) or g(r,ibn), g(r,ir), g(r,irm), g(r,find(h,"HOS")), g(r,find(h,"TL")), g(r,ist))
# PGV
h,d = sheet_rows(r"C:\Parkgroup Data\PGV Sales.xlsx","Commission")
iu=find(h,"Unit"); ib=find(h,"Broker Name"); ir=find(h,"Rate"); irm=find(h,"RM Name"); ist=find(h,"Payment Status")
for r in d: add("PGV", g(r,iu), g(r,ib), g(r,ir), g(r,irm), g(r,find(h,"HOS")), g(r,find(h,"TL")), g(r,ist))
# PRY Commission
h,d = sheet_rows(r"C:\Parkgroup Data\PRY-Sales Sheet.xlsx"," Commission")
iu=find(h,"Unit"); ib=find(h,"Broker Name"); ir=find(h,"Rate"); irm=find(h,"RM Name"); ist=find(h,"Payment Status")
for r in d: add("PRY", g(r,iu), g(r,ib), g(r,ir), g(r,irm), g(r,find(h,"HOS")), g(r,find(h,"TL")), g(r,ist))
# PRY External Commission (overrides / adds rate+broker)
h,d = sheet_rows(r"C:\Parkgroup Data\PRY-Sales Sheet.xlsx","External Commission")
iu=find(h,"Unit"); ib=find(h,"External Broker"); ic=find(h,"Commission %"); ist=find(h,"Payment Status"); irm=find(h,"RM")
for r in d: add("PRY", g(r,iu), g(r,ib), g(r,ic), g(r,irm), None, None, g(r,ist), note="ext")
# PBR2
h,d = sheet_rows(r"C:\Parkgroup Data\PBR2 Sales.xlsx","PBR2")
iu=find(h,"Unit No"); ib=find(h,"Broker Company"); ibn=find(h,"BROKER NAME As Per")
for r in d: add("PBR2", g(r,iu), g(r,ib) or g(r,ibn), None, None, None, None, None)

p=r"C:\Parkgroup Data\odoo_mcp\data\commissions.csv"
with open(p,"w",newline="",encoding="utf-8") as fh:
    w=csv.DictWriter(fh, fieldnames=list(out[0].keys())); w.writeheader(); w.writerows(out)
print("wrote", p, len(out), "rows")
from collections import Counter
for proj in ("PBR1","PBR2","PGV","PRY"):
    rs=[o for o in out if o["project"]==proj]
    wb=sum(1 for o in rs if o["broker"]); wr=sum(1 for o in rs if o["ext_rate"] not in (None,""))
    print(f"  {proj}: rows={len(rs)} with_broker={wb} with_rate={wr} rates={sorted(set(o['ext_rate'] for o in rs if o['ext_rate'] not in (None,''))) }")
