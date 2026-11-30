import sys,json,xmlrpc.client,datetime as dt
sys.path.insert(0,r'C:\Parkgroup Data\audit\bank-recon-correction-register-2026-11-18\scripts')
from pgre_draft import creds
url,db,login,key=creds();uid=xmlrpc.client.ServerProxy(url+'/xmlrpc/2/common').authenticate(db,login,key,{})
assert uid,'Authentication failed'
p=xmlrpc.client.ServerProxy(url+'/xmlrpc/2/object',allow_none=True)
def read(model,method,*a,**kw):
 assert method in ['search_read','read','search_count','fields_get']
 return p.execute_kw(db,uid,key,model,method,list(a),kw)
accounts=read('account.account','search_read',[['account_type','=','asset_cash']],fields=['name','code','company_ids','account_type'],limit=0)
journals=read('account.journal','search_read',[['type','in',['bank','cash']]],fields=['name','code','type','company_id','default_account_id','currency_id'],limit=0)
companies=read('res.company','search_read',[],fields=['name','currency_id'],limit=0)
f=r'C:\Parkgroup Data\audit\retention-mom-2026-11-20\evidence\fresh_account_discovery.json'
obj={'read_at':dt.datetime.now().isoformat(timespec='seconds'),'accounts':accounts,'journals':journals,'companies':companies}
with open(f,'w',encoding='utf-8') as h:json.dump(obj,h,ensure_ascii=False,indent=2)
print(json.dumps(obj,ensure_ascii=True))
