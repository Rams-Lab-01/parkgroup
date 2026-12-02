"""Second copies by number: an unmatched, unbound migrated Odoo entry that carries the number of a posted PGRE entry
which Odoo already holds exactly (another entry, same company/date/lines) - PGRE has one, Odoo two.
usage: python numdup.py <odoo_moves.json> <pgre.pkl> <out_ids.txt> <out_twins.csv>"""
import csv,json,pickle,re,sys
from collections import Counter,defaultdict
ODOO2PGRE={1:6,58:2,64:1,65:3,66:4,67:5,68:7};N={1:'PHI',2:'PGI',3:'PRED',4:'PBR',5:'AIWA',6:'PRES',7:'PINV'}
ak=lambda n:re.sub(r'\s+',' ',(n or '').strip().lower())
OL=json.load(open(sys.argv[1],encoding='utf-8'));P=pickle.load(open(sys.argv[2],'rb'))
acc={i:ak(a['name']) for i,a in P['acc'].items()}
pl=defaultdict(list)
for l in P['lines']:
    if l['account_id']: pl[l['move_id'][0]].append((acc.get(l['account_id'][0]),round(l['balance'],2)))
fp=lambda ls:tuple(sorted((a,b) for a,b in ls if abs(b)>=0.005))
okey=lambda o:(ODOO2PGRE[o['co']],o['date'],fp((ak(x[0]),x[1]) for x in o['ls'] or []))
pkey=lambda p:(p['company_id'][0],p['date'],fp(pl[p['id']]))
PP=[m for m in P['moves'] if m['state']=='posted']
pc=Counter(pkey(m) for m in PP)
byk=defaultdict(list)
for o in OL: byk[okey(o)].append(o['id'])
sp=dict(pc);un=set()
for o in sorted(OL,key=lambda o:o['id']):
    k=okey(o)
    if sp.get(k,0)>0: sp[k]-=1
    else: un.add(o['id'])
names=defaultdict(list)
for m in P['moves']:
    names[m['name']].append(m)
    for n in re.findall(r'(?:Was|Moved from)\s+(\S+)',m['ref'] or ''): names[n].append(m)
legacy=lambda o:({re.sub(r'\s*\[\w+\]$','',o['name'] or '').strip()}|set(re.findall(r'Old Name:\s*(\S+)',o['ref'] or '')))-{'','/'}
out=[];res=Counter();used=Counter()
for o in sorted(OL,key=lambda o:o['id']):
    if o['id'] not in un or o['b'] or not ('2026-10-08'<=(o['cd'] or '')<='2026-10-10'): continue
    cands={m['id']:m for n in legacy(o) for m in names.get(n,[]) if m['state']=='posted' and round(abs(m['amount_total'] or 0),2)==round(abs(o['amt'] or 0),2)}
    if len(cands)!=1: continue
    m=list(cands.values())[0];k=pkey(m)
    held=[x for x in byk.get(k,[]) if x not in un and x!=o['id']]   # exact copies that count as matched
    if len(held)>=pc[k]+used[k]*0 and held:
        res[(N[k[0]],'same co' if ODOO2PGRE[o['co']]==k[0] else 'other co')]+=1
        out.append((o['id'],held[0],m['name']))
for k,v in sorted(res.items()): print(v,k)
open(sys.argv[3],'w').write(','.join(str(x[0]) for x in out))
csv.writer(open(sys.argv[4],'w',newline='')).writerows([(a,b,'DUPLICATE') for a,b,_ in out])
print('second copies',len(out))
