import sys,json,xmlrpc.client,datetime as dt,time
sys.path.insert(0,r'C:\Parkgroup Data\audit\bank-recon-correction-register-2026-11-18\scripts')
from pgre_draft import creds
url,db,login,key=creds();uid=xmlrpc.client.ServerProxy(url+'/xmlrpc/2/common').authenticate(db,login,key,{})
assert uid
p=xmlrpc.client.ServerProxy(url+'/xmlrpc/2/object',allow_none=True)
def read(model,method,*a,**kw):
 assert method in ['search_read','read','search_count']
 return p.execute_kw(db,uid,key,model,method,list(a),kw)
base=r'C:\Parkgroup Data\audit\retention-mom-2026-11-20\evidence'
dis=json.load(open(base+r'\fresh_account_discovery.json',encoding='utf-8'));ids=[a['id'] for a in dis['accounts']]
fields=['id','account_id','company_id','move_id','journal_id','partner_id','date','debit','credit','balance','amount_currency','currency_id','parent_state','name','ref']
rows=read('account.move.line','search_read',[['account_id','in',ids],['date','<=','2026-11-20']],fields=fields,order='id',limit=0)
assert len(rows)==read('account.move.line','search_count',[['account_id','in',ids],['date','<=','2026-11-20']])
obj={'read_at':dt.datetime.now().isoformat(timespec='seconds'),'source':'Live Odoo read-only XMLRPC, account_type=asset_cash, all companies, through 2026-11-20','discovery':dis,'lines':rows}
with open(base+r'\fresh_all_gl.json','w',encoding='utf-8') as f:json.dump(obj,f,ensure_ascii=False)
from collections import defaultdict
g=defaultdict(lambda:[0,0.0])
for r in rows:
 if r['parent_state']=='posted':
  k=(r['account_id'][0],r['account_id'][1],r['company_id'][1]);g[k][0]+=1;g[k][1]+=r['balance']
print('LIVE',obj['read_at'],'lines',len(rows))
for k,v in sorted(g.items()):print(k,v[0],round(v[1],2))
