import sys,json,datetime as dt,xmlrpc.client,openpyxl,pandas as pd
sys.path.insert(0,r'C:\Parkgroup Data\audit\bank-recon-correction-register-2026-11-18\scripts')
from pgre_draft import creds
url,db,login,key=creds();uid=xmlrpc.client.ServerProxy(url+'/xmlrpc/2/common').authenticate(db,login,key,{})
p=xmlrpc.client.ServerProxy(url+'/xmlrpc/2/object',allow_none=True)
def read(model,method,*a,**kw):
 assert method in ['search_read','read','search_count']
 return p.execute_kw(db,uid,key,model,method,list(a),kw)
base=r'C:\Parkgroup Data\audit\retention-mom-2026-11-20\evidence'
j=json.load(open(base+r'\fresh_all_gl.json',encoding='utf-8'))
ids=[4641,4642,4650,4651,4259,4260,4261,6510,6513,6753,6504,2165,2375]
cashids=[a['id'] for a in j['discovery']['accounts'] if a['name'].strip().lower() in ['cash','cash in hand','cash- aj','old cash aj','old cash- aj']]
ls=read('account.move.line','search_read',[['account_id','in',ids+cashids],['date','<=','2026-10-31']],fields=['id','account_id','company_id','move_id','date','balance','parent_state','name','ref','write_date','create_date'],limit=0)
sel=[r for r in ls if r['parent_state']=='posted' and (r['account_id'][0] in [4651,4261,6753] or (r['account_id'][0] in [4650,4260,6513] and (abs(r['balance'])<2 or 'recon' in str(r['ref']).lower() or 'interest' in str(r['name']).lower())))]
moveids=sorted(set(r['move_id'][0] for r in sel))
cp=read('account.move.line','search_read',[['move_id','in',moveids]],fields=['id','account_id','company_id','move_id','date','balance','parent_state','partner_id','name','ref'],limit=0)
w=openpyxl.load_workbook(r'C:\Parkgroup Data\reports\PGD-Bank-Reconciliation-31Oct2026.xlsx',read_only=True,data_only=True)
prior=[]
for s in w:
 if s.title in ['REPORT','ITEMS']:continue
 for n,r in enumerate(s.iter_rows(values_only=True),1):
  if isinstance(r[0],str) and any(k in r[0].lower() for k in ['balance as per','variance','bank: balance','bank: interest']):prior.append({'sheet':s.title,'row':n,'label':r[0],'amount':r[4] if len(r)>4 else None})
oldcash=[]
out={'read_at':dt.datetime.now().isoformat(timespec='seconds'),'ledger':ls,'selected_counterparts':cp,'prior_closing_rows':prior,'prior_cash_source_lines':oldcash}
f=base+r'\october_proof.json'
with open(f,'w',encoding='utf-8') as h:json.dump(out,h,ensure_ascii=False,default=str)
print('READ',out['read_at'],'current lines',len(ls),'counterparts',len(cp),'prior cash lines',len(oldcash))
