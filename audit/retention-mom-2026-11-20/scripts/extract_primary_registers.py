import openpyxl,json,datetime as dt,hashlib
p=r'C:\Parkgroup Data\audit\bank-recon-recheck-2026-11-19\evidence\funds_dl\PGD-Funds-19Nov-download.xlsx'
w=openpyxl.load_workbook(p,read_only=True,data_only=True)
names=['PBR1-UBL','PBR1-FAB','PBR2-MSHQ','PBR1-Escrow-RAK','PBR2-Escrow-MSHQ','PRY-UBL (IC3)','PRY-UBL (IC3) Escrow','PH-UBL','PGI_MSHQ_PGS','PGI_MSHQ_USD','Cash Account']
out={'source':p,'sha256':hashlib.sha256(open(p,'rb').read()).hexdigest(),'sheets':{}}
for name in names:
 out['sheets'][name]=[[v.isoformat() if isinstance(v,(dt.datetime,dt.date)) else v for v in r] for r in w[name].iter_rows(values_only=True)]
f=r'C:\Parkgroup Data\audit\retention-mom-2026-11-20\evidence\fresh_primary_registers.json'
with open(f,'w',encoding='utf-8') as h:json.dump(out,h,ensure_ascii=False)
print('Extracted',[(s,len(r)) for s,r in out['sheets'].items()])
