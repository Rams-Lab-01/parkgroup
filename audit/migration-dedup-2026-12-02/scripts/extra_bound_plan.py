"""Read-only: sync-bound Odoo entries that differ from their PGRE entry while another, unbound Odoo entry equals it
exactly (PGRE holds it once, Odoo twice). Output rows: bound_move, exact_move, pgre_move_id - for fix_extra_bound.py.
Journal-entry bindings only (payments are left).
usage: python extra_bound_plan.py <odoo_moves.json> <pgre.pkl> <out.csv>"""
import csv, json, pickle, re, sys
from collections import Counter, defaultdict
ODOO2PGRE = {1: 6, 58: 2, 64: 1, 65: 3, 66: 4, 67: 5, 68: 7}
ak = lambda n: re.sub(r'\s+', ' ', (n or '').strip().lower())
OL = json.load(open(sys.argv[1], encoding='utf-8')); P = pickle.load(open(sys.argv[2], 'rb'))
acc = {i: ak(a['name']) for i, a in P['acc'].items()}
pl = defaultdict(list)
for l in P['lines']:
    if l['account_id']:
        pl[l['move_id'][0]].append((acc.get(l['account_id'][0]), round(l['balance'], 2)))
fp = lambda ls: tuple(sorted((a, b) for a, b in ls if abs(b) >= 0.005))
okey = lambda o: (ODOO2PGRE[o['co']], o['date'], fp((ak(x[0]), x[1]) for x in o['ls'] or []))
pkey = lambda p: (p['company_id'][0], p['date'], fp(pl[p['id']]))
PP = [m for m in P['moves'] if m['state'] == 'posted']; pm = {m['id']: m for m in P['moves']}
pc = Counter(pkey(m) for m in PP)
sp, uo = dict(pc), set()
for o in sorted(OL, key=lambda o: o['id']):
    k = okey(o)
    if sp.get(k, 0) > 0: sp[k] -= 1
    else: uo.add(o['id'])
byk = defaultdict(list)
for o in OL: byk[okey(o)].append(o)
rows = []
for o in OL:
    if o['id'] not in uo or o['pay'] or not o['b']: continue
    tg = [x for k, x, st in o['b'] if k == 'm' and x in pm and pm[x]['state'] == 'posted']
    if len(tg) != 1: continue
    k = pkey(pm[tg[0]])
    if okey(o) == k: continue
    ex = [e for e in byk[k] if e['id'] not in uo and not e['b']]
    if ex and len([e for e in byk[k] if e['id'] not in uo]) >= pc[k]:
        rows.append((o['id'], ex[0]['id'], tg[0]))
csv.writer(open(sys.argv[3], 'w', newline='')).writerows(rows)
print('bound copies to drop', len(rows))
