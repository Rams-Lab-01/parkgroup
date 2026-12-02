"""Read-only: why do unmatched entries not match? Relax one key at a time, greedily (each entry used once):
company (right entry, other company), date (same entry, other date), account (same company/date/amounts, other account
names), amount-only (same company/date/total). The rest are 'missing in Odoo' (PGRE only) / 'extra in Odoo' (Odoo only).
usage: python gap_kinds.py <odoo_moves.json> <pgre.pkl>"""
import json, pickle, re, sys
from collections import Counter, defaultdict
ODOO2PGRE = {1: 6, 58: 2, 64: 1, 65: 3, 66: 4, 67: 5, 68: 7}
N = {1: 'PHI', 2: 'PGI', 3: 'PRED', 4: 'PBR', 5: 'AIWA', 6: 'PRES', 7: 'PINV'}
ak = lambda n: re.sub(r'\s+', ' ', (n or '').strip().lower())
O = json.load(open(sys.argv[1], encoding='utf-8')); P = pickle.load(open(sys.argv[2], 'rb'))
acc = {i: ak(a['name']) for i, a in P['acc'].items()}
pl = defaultdict(list)
for l in P['lines']:
    if l['account_id']:
        pl[l['move_id'][0]].append((acc.get(l['account_id'][0]), round(l['balance'], 2)))
fp = lambda ls: tuple(sorted((a, b) for a, b in ls if abs(b) >= 0.005))
pe = [(m['company_id'][0], m['date'], fp(pl[m['id']])) for m in P['moves'] if m['state'] == 'posted']
oe = [(ODOO2PGRE.get(o['co']), o['date'], fp((ak(x[0]), x[1]) for x in (o['ls'] or []))) for o in O]
pc, oc = Counter(pe), Counter(oe)
lp, lo = list((pc - oc).elements()), list((oc - pc).elements())
amt = lambda k: tuple(sorted(b for _, b in k[2]))
tot = lambda k: round(sum(b for _, b in k[2] if b > 0), 2)
rel = [('other company', lambda k: (k[1], k[2])), ('other date', lambda k: (k[0], k[2])),
       ('other account names', lambda k: (k[0], k[1], amt(k))), ('same total, lines differ', lambda k: (k[0], k[1], tot(k)))]
res = Counter(); byco = defaultdict(Counter)
for name, key in rel:
    idx = defaultdict(list)
    for j, k in enumerate(lo):
        if k is not None: idx[key(k)].append(j)
    for i, k in enumerate(lp):
        if k is None: continue
        c = idx.get(key(k))
        if c:
            j = c.pop(); lo[j] = None; lp[i] = None; res[name] += 1; byco[N[k[0]]][name] += 1
res['missing in Odoo'] = sum(1 for k in lp if k); res['extra in Odoo'] = sum(1 for k in lo if k)
for k in lp:
    if k: byco[N[k[0]]]['missing in Odoo'] += 1
for k in lo:
    if k: byco[N.get(k[0], k[0])]['extra in Odoo'] += 1
print(dict(res))
for c, v in sorted(byco.items()): print('  ', c, dict(v))
