import openpyxl,json,datetime as dt,collections,hashlib
p=r'C:\Parkgroup Data\audit\bank-recon-recheck-2026-11-19\evidence\funds_dl\PGD-Funds-19Nov-download.xlsx'
w=openpyxl.load_workbook(p,read_only=True,data_only=True)
out={'source':p,'sha256':hashlib.sha256(open(p,'rb').read()).hexdigest(),'projects':{}}
for project,s,di,oi,gi in [('PBR1','PBR1-Escrow-RAK',2,5,10),('PBR2','PBR2-Escrow-MSHQ',3,6,10)]:
 rows=[];last=None
 for n,r in enumerate(w[s].iter_rows(values_only=True),1):
  if n<=2:continue
  d=r[di];o=r[oi] if isinstance(r[oi],(int,float)) else 0
  if isinstance(d,dt.datetime):last=max(last or d,d)
  if o:rows.append({'row':n,'date':str(d)[:10],'amount':o,'gl':str(r[gi] or '').strip(),'desc':str(r[4] if project=='PBR1' else r[5]),'remarks':str(r[14] or ''),'status':str(r[15] or '')})
 out['projects'][project]={'last_date':str(last),'rows':rows}
 print(project,'last',last,'debits',len(rows),'total',sum(r['amount'] for r in rows),'Nov',sum(r['amount'] for r in rows if r['date']>='2026-11-01'))
f=r'C:\Parkgroup Data\audit\retention-mom-2026-11-20\evidence\later_register_evidence.json'
with open(f,'w',encoding='utf-8') as h:json.dump(out,h,ensure_ascii=False,indent=2)
print('Evidence saved')
