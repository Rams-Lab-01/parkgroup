"""Read-only check after the deletion: for every deleted entry, PGRE must not hold more posted entries with identical
lines (company, date, account name + amount) than Odoo keeps. A group where PGRE has more = a deleted entry was Odoo's
only copy of a second identical PGRE entry -> restore it.
usage: python recount.py <odoo_moves.json> <pgre.pkl> <deleted_ids.txt> <out_restore_ids.txt>"""
import json, pickle, re, sys
from collections import Counter, defaultdict
ODOO2PGRE = {1: 6, 58: 2, 64: 1, 65: 3, 66: 4, 67: 5, 68: 7}
ak = lambda n: re.sub(r'\s+', ' ', (n or '').strip().lower())
O = {o['id']: o for o in json.load(open(sys.argv[1], encoding='utf-8'))}
P = pickle.load(open(sys.argv[2], 'rb'))
dele = set(int(x) for x in open(sys.argv[3]).read().split(',') if x)
acc = {i: ak(a['name']) for i, a in P['acc'].items()}
pl = defaultdict(list)
for l in P['lines']:
    if l['account_id']:
        pl[l['move_id'][0]].append((acc.get(l['account_id'][0]), round(l['balance'], 2)))
fp = lambda ls: tuple(sorted((a, b) for a, b in ls if abs(b) >= 0.005))
pg = Counter()
for m in P['moves']:
    if m['state'] == 'posted':
        pg[(m['company_id'][0], m['date'], fp(pl[m['id']]))] += 1
keep, gone = Counter(), defaultdict(list)
for i, o in O.items():
    k = (ODOO2PGRE.get(o['co']), o['date'], fp((ak(x[0]), x[1]) for x in (o['ls'] or [])))
    if i in dele:
        gone[k].append(i)
    else:
        keep[k] += 1
restore = []
for k, ids in gone.items():
    short = pg[k] - keep[k]           # PGRE entries of this shape that Odoo no longer holds
    if short > 0:
        restore += sorted(ids)[:short]
open(sys.argv[4], 'w').write(','.join(map(str, restore)))
print('deleted groups', len(gone), '| entries to restore (Odoo now holds fewer than PGRE)', len(restore), restore[:20])
