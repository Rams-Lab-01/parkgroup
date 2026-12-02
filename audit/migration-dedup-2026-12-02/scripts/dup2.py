import json,pickle,re
from collections import Counter,defaultdict
ODOO2PGRE={1:6,58:2,64:1,65:3,66:4,67:5,68:7};N={1:'PHI',2:'PGI',3:'PRED',4:'PBR',5:'AIWA',6:'PRES',7:'PINV'}
ak=lambda n:re.sub(r'\s+',' ',(n or '').strip().lower())
OL=json.load(open('p_moves_after.json',encoding='utf-8'));O={o['id']:o for o in OL};P=pickle.load(open('pgre_now.pkl','rb'))
un=set(json.load(open('unmatched_ids.json')))
acc={i:ak(a['name']) for i,a in P['acc'].items()}
pl=defaultdict(list)
for l in P['lines']:
    if l['account_id']: pl[l['move_id'][0]].append((acc.get(l['account_id'][0]),round(l['balance'],2)))
fp=lambda ls:tuple(sorted((a,b) for a,b in ls if abs(b)>=0.005))
pm={m['id']:m for m in P['moves']};pay={p['id']:p['move_id'][0] for p in P['pays'] if p['move_id']}
okey=lambda o:(ODOO2PGRE[o['co']],o['date'],fp((ak(x[0]),x[1]) for x in o['ls'] or []))
pkey=lambda p:(p['company_id'][0],p['date'],fp(pl[p['id']]))
pc=Counter(pkey(m) for m in P['moves'] if m['state']=='posted')
byk=defaultdict(list)
for o in OL: byk[okey(o)].append(o['id'])
src=lambda o:'bound' if o['b'] else ('mig' if '2026-10-08'<=(o['cd'] or '')<='2026-10-10' else 'native')
res=Counter();rows=[]
for i in sorted(un):
    o=O[i]
    tg=sorted({(x if k=='m' else pay.get(x)) for k,x,st in (o['b'] or [])}-{None})
    if not tg: continue
    p=pm.get(tg[0])
    if not p or p['state']!='posted': continue
    k=pkey(p); exact=byk.get(k,[])
    if len(exact)>=pc[k] and i not in exact:   # PGRE entry fully held elsewhere: this bound copy is surplus
        res[(N[k[0]],'bound copy surplus, others',Counter(src(O[e]) for e in exact).most_common(1)[0][0])]+=1
        rows.append((i,'surplus_bound',p['name'],exact))
    elif i in exact and len(exact)>pc[k]:
        others=[e for e in exact if e!=i]
        res[(N[k[0]],'same key duplicated',tuple(sorted(src(O[e]) for e in others)))]+=1
        rows.append((i,'twin',p['name'],others))
for k,v in sorted(res.items(),key=lambda x:-x[1]): print(v,k)
json.dump(rows,open('dup2.json','w'))
