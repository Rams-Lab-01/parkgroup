"""Read-only: second gate for classify.py's delete candidates. A candidate is safe only when its lines (account name +
amount) equal the PGRE original's lines, and for a DUPLICATE also the kept copy's lines; otherwise deleting it would move
an account away from PGRE (e.g. the kept copy sits on a differently named account).
usage: python acct_check.py <odoo_moves.json> <pgre.pkl> <classify.csv> <out_ids.txt> <out.csv>"""
import csv, json, pickle, re, sys, collections
sys.path.insert(0, r'C:\Parkgroup Data\audit\pgre-funds-gsheet-2026-11-24\scripts')
from ro import call
O = {o['id']: o for o in json.load(open(sys.argv[1], encoding='utf-8'))}
P = pickle.load(open(sys.argv[2], 'rb'))
R = list(csv.DictReader(open(sys.argv[3], encoding='utf-8')))
ak = lambda n: re.sub(r'\s+', ' ', (n or '').strip().lower())
acc = {i: ak(a['name']) for i, a in P['acc'].items()}
pl = collections.defaultdict(list)
add = lambda l: l['account_id'] and pl[l['move_id'][0]].append((acc.get(l['account_id'][0]), round(l['balance'], 2)))
for l in P['lines']:
    add(l)
can = [int(r['pgre_id']) for r in R if r['class'] == 'CANCELLED_IN_PGRE']
for l in call('account.move.line', 'search_read', [('move_id', 'in', can)], ['move_id', 'account_id', 'balance'],
              context={'allowed_company_ids': [1, 2, 3, 4, 5, 6, 7]}):
    add(l)
fp = lambda ls: tuple(sorted((a, b) for a, b in ls if abs(b) >= 0.005))
ofp = lambda i: fp((ak(x[0]), x[1]) for x in (O[i]['ls'] or []))
out, c = [], collections.Counter()
for r in R:
    if r['class'] not in ('DUPLICATE', 'CANCELLED_IN_PGRE'):
        continue
    x, p = int(r['odoo_move']), int(r['pgre_id'])
    xe = ofp(x) == fp(pl[p])
    te = ofp(int(r['odoo_twin'])) == fp(pl[p]) if r['odoo_twin'] else True
    why = 'ok' if xe and te else ('copy accounts differ from PGRE' if not xe else 'kept copy accounts differ from PGRE')
    c[(r['class'], why)] += 1
    out.append([x, r['class'], why, r['odoo_twin']])
for k, v in sorted(c.items()):
    print(k, v)
safe = [str(o[0]) for o in out if o[2] == 'ok']
open(sys.argv[4], 'w').write(','.join(safe))
csv.writer(open(sys.argv[5], 'w', newline='')).writerows([['odoo_move', 'class', 'account_check', 'odoo_twin']] + out)
print('safe delete set', len(safe))
