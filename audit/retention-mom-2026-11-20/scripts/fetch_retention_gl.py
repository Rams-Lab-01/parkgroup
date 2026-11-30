"""Read-only final dual-cutoff retention GL evidence. Account IDs, NOT account codes: 4651 / 4261."""
import sys,csv,json,datetime as dt,xmlrpc.client
sys.path.insert(0,r'C:\Parkgroup Data\audit\bank-recon-correction-register-2026-11-18\scripts')
from pgre_draft import creds
import numpy,pandas
url,db,login,key=creds()
uid=xmlrpc.client.ServerProxy(url+'/xmlrpc/2/common').authenticate(db,login,key,{})
assert uid,'Authentication failed'
proxy=xmlrpc.client.ServerProxy(url+'/xmlrpc/2/object',allow_none=True)
def read(model,method,*args,**kwargs):
 assert method in ('search_read','read','search_count')
 return proxy.execute_kw(db,uid,key,model,method,list(args),kwargs)
accounts=read('account.account','read',[4651,4261],fields=['name','code','company_ids'])
rows=read('account.move.line','search_read',[['account_id','in',[4651,4261]],['date','<=','2026-11-20']],fields=['id','account_id','company_id','move_id','date','debit','credit','balance','parent_state','name','ref'],order='date,id',limit=0)
for r in rows:
 r['project']='PBR1' if r['account_id'][0]==4651 else 'PBR2'
 r['month']=r['date'][:7]
base=r'C:\Parkgroup Data\audit\retention-mom-2026-11-20\evidence'
now=dt.datetime.now().isoformat(timespec='seconds')
result={'read_at_device':now,'numpy':numpy.__version__,'pandas':pandas.__version__,'accounts':accounts,'cutoff':'2026-11-20','rows':rows}
with open(base+r'\final_live_gl.json','w',encoding='utf-8') as f: json.dump(result,f,ensure_ascii=False,indent=2)
with open(base+r'\final_live_gl.csv','w',encoding='utf-8',newline='') as f:
 w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
print(json.dumps(result,ensure_ascii=True,separators=(',',':')))
