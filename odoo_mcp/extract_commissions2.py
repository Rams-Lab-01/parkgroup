"""Extract per-unit commission amounts + sale prices from workbooks and
reverse-calculate external rate = commission_amount / sale_price (rate kept if present).
No data -> rate 0. Output: data/commissions2.csv (merged by project+unit)."""
import openpyxl, csv, re, sys
for s in ("stdout","stderr"):
    st=getattr(sys,s,None)
    if st and hasattr(st,"reconfigure"):
        try: st.reconfigure(encoding="utf-8", errors="replace")
        except Exception: pass

def load(path, sheet):
    wb=openpyxl.load_workbook(path, read_only=True, data_only=True)
    if sheet not in wb.sheetnames:
        wb.close(); return []
    ws=wb[sheet]; rows=[r for r in ws.iter_rows(values_only=True)]
    wb.close()
    hi=0; bn=-1
    for i,r in enumerate(rows[:14]):
        n=sum(1 for c in r if c not in (None,""))
        if n>bn: bn=n; hi=i
    hdr=[(str(c).strip().lower() if c not in (None,"") else "") for c in rows[hi]]
    data=[r for r in rows[hi+1:] if any(c not in (None,"") for c in r)]
    return (hdr, data)

def col(hdr, *names):
    for n in names:
        nl=n.lower()
        if nl in hdr: return hdr.index(nl)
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
def upsert(project, unit, d):
    u=re.sub(r"(?i)^unit\s*","",str(unit or "")).strip()
    if not u: return
    key=(project,u)
    rec=recs.setdefault(key, dict(project=project, unit=u, sale_price=None, broker="", ext_rate=None, ext_amount=None,
                                  rm="", rm_amt=None, hos_amt=None, tl_amt=None, ext_status=""))
    for k,v in d.items():
        if k=="broker" and (v or not rec[k]): rec[k]=v or rec[k]
        elif k=="rm" and (v or not rec[k]): rec[k]=v or rec[k]
        elif v is not None: rec[k]=v

def ingest(project, rows, price_cols, broker_cols, rate_cols, amt_cols, rm_cols, rmamt_cols, hos_cols, tl_cols, status_cols):
    hdr,data=rows
    ip=col(hdr,*price_cols); ib=col(hdr,*broker_cols); ir=col(hdr,*rate_cols); ia=col(hdr,*amt_cols)
    iu=col(hdr,"unit","UNIT","Unit No.".lower()); irm=col(hdr,*rm_cols); iram=col(hdr,*rmamt_cols)
    ihos=col(hdr,*hos_cols); itl=col(hdr,*tl_cols); ist=col(hdr,*status_cols)
    if iu is None: iu=col(hdr,"unit")
    for r in data:
        price=num(r,ip); amt=num(r,ia); rate=num(r,ir)
        d=dict(sale_price=price, broker=txt(r,ib), ext_rate=rate, ext_amount=amt,
               rm=txt(r,irm), rm_amt=num(r,iram), hos_amt=num(r,ihos), tl_amt=num(r,itl), ext_status=txt(r,ist))
        upsert(project, txt(r,iu), d)

ingest("PBR1", load(r"C:\Parkgroup Data\PBR1 Sales.xlsx","PBR1 Commission"),
    ("Sold Value","UNIT PRICE"), ("BROKER COMPANY","BROKER NAME"),
    ("Commission Invoiced %"), ("Commission Invoiced","Commission Paid"),
    ("RM NAME"),(),(),(),())
ingest("PBR2", load(r"C:\Parkgroup Data\PBR2 Sales.xlsx","PBR2"),
    ("Sold Value","UNIT PRICE"), ("Broker Company","BROKER NAME As Per RF"),
    (), ("Commission Invoiced","Commission Paid"),
    (),(),(),(),())
ingest("PGV", load(r"C:\Parkgroup Data\PGV Sales.xlsx","Commission"),
    ("Sale Price",), ("Broker Name",), ("Rate",), ("Total Amount",),
    ("RM Name",), ("RM @ 0.5%",), ("HOS @ 0.3%",), ("TL @ 0.2%",), ("Payment Status",))
ingest("PRY", load(r"C:\Parkgroup Data\PRY-Sales Sheet.xlsx"," Commission"),
    ("Sale Price",), ("Broker Name",), ("Rate",), ("Total Amount",),
    ("RM Name",), ("RM @ 0.5%",), ("HOS @ 0.3%",), ("TL @ 0.2%",), ("Payment Status",))
ingest("PRY", load(r"C:\Parkgroup Data\PRY-Sales Sheet.xlsx","External Commission"),
    ("Unit Price",), ("External Broker",), ("Commission %",), ("Comission + VAT",),
    ("RM",), ("RM Commission",), (), (), ("Payment Status",))

# reverse-calc
import statistics
byproj={}
for (project,u),r in recs.items():
    sp=r.get("sale_price"); amt=r.get("ext_amount"); rate=r.get("ext_rate")
    calc=None
    if rate in (None,0) and amt and sp:
        calc=amt/sp
    r["ext_rate_final"]= round(rate,4) if rate else (round(calc,4) if calc is not None else 0)
    r["reverse_calced"]= 1 if (rate in (None,0) and calc is not None) else 0
    byproj.setdefault(project,[]).append(r)

p=r"C:\Parkgroup Data\odoo_mcp\data\commissions2.csv"
with open(p,"w",newline="",encoding="utf-8") as fh:
    w=csv.DictWriter(fh, fieldnames=list(list(recs.values())[0].keys())); w.writeheader()
    for r in sorted(recs.values(), key=lambda x:(x["project"],x["unit"])): w.writerow(r)
print("wrote", p, len(recs), "unit rows")
for proj in byproj:
    rs=byproj[proj]
    withb=sum(1 for r in rs if r["broker"]); withrate=sum(1 for r in rs if r["ext_rate_final"]); rev=sum(1 for r in rs if r["reverse_calced"])
    vals=[r["ext_rate_final"] for r in rs if r["ext_rate_final"] and 0<r["ext_rate_final"]<0.3]
    print(f"  {proj}: units={len(rs)} broker={withb} ext_rate={withrate} (reverse={rev}) rate_range=" + (f"{min(vals):.3f}-{max(vals):.3f} med={statistics.median(vals):.3f}" if vals else "n/a"))
