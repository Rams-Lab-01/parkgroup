import json,pickle,re,csv
from collections import Counter,defaultdict
exec(open('dup2.py').read().split("res=Counter()")[0])
rev={}
for r in csv.DictReader(open(r'C:/Parkgroup Data/audit/migration-dedup-2026-12-02/evidence/review_register.csv',encoding='utf-8')):
    rev[int(r['odoo_move'])]=r.get('reason') or r.get('why') or list(r.values())[-1]
res=Counter();cand=[]
for k,ids in byk.items():
    n=len(ids)-pc.get(k,0)
    if pc.get(k,0)==0 or n<=0: continue
    order=sorted(ids,key=lambda e:({'mig':0,'native':1,'bound':2}[src(O[e])],-e))
    for e in order[:n]:
        res[(N[k[0]],src(O[e]),O[e]['type'],'in review' if e in rev else '')]+=1
        cand.append(e)
for k,v in sorted(res.items(),key=lambda x:-x[1]): print(v,k)
print(len(cand))
json.dump(cand,open('surplus_ids.json','w'))
print(Counter(str(rev[e])[:60] for e in cand if e in rev).most_common(8))
