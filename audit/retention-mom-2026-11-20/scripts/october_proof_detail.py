import sys,json,xmlrpc.client,openpyxl,re,pickle
sys.path.insert(0,r'C:\Parkgroup Data\audit\bank-recon-correction-register-2026-11-18\scripts')
from pgre_draft import creds
url,db,login,key=creds();uid=xmlrpc.client.ServerProxy(url+'/xmlrpc/2/common').authenticate(db,login,key,{})
p=xmlrpc.client.ServerProxy(url+'/xmlrpc/2/object',allow_none=True)
def read(model,method,*a,**kw):
 assert method in ['read','search_read','search_count']
 return p.execute_kw(db,uid,key,model,method,list(a),kw)
base=r'C:\Parkgroup Data\audit\retention-mom-2026-11-20\evidence'
ls=read('account.move.line','read',[71303,75870,74049],fields=['account_id','move_id','partner_id','date','balance','name','ref'])
mids=[r['move_id'][0] for r in ls]
cp=read('account.move.line','search_read',[['move_id','in',mids]],fields=['account_id','move_id','partner_id','date','balance','name','ref'],limit=0)
w=openpyxl.load_workbook(r'C:\Parkgroup Data\reports\PGD-Bank-Reconciliation-31Oct2026.xlsx',read_only=True,data_only=True)
rows=list(w['CASH'].iter_rows(values_only=True));oldcash={'head':rows[:20],'line_rows':[r[:7] for r in rows if any('line ' in str(v) for v in r[:7])]}
# Historical source is read-only; use pandas' compatibility unpickler only if available.
try:
 from pandas.compat import pickle_compat
 with open(r'C:\Parkgroup Data\audit\bank-recon-recheck-2026-11-19\evidence\cash_vouchers.pkl','rb') as f:cv=pickle_compat.load(f)
 oldcash['history']=[{'id':int(r.id),'balance':float(r.balance),'date':str(r.date)[:10],'move':str(r.move)} for r in cv.itertuples() if str(r.date)[:10]<='2026-10-31']
 oldcash['history_status']='Recovered compatibility read'
except Exception as e:oldcash['history_status']=type(e).__name__
f=base+r'\october_detail.json'
with open(f,'w',encoding='utf-8') as h:json.dump({'near_amount_candidates':ls,'counterparts':cp,'prior_cash':oldcash},h,default=str,ensure_ascii=False)
print('candidate lines',len(ls),'cash history status',oldcash['history_status'])
