"""Read-only: third and final gate for the delete candidates - deleting must not move Odoo away from PGRE anywhere.

Starts from the month check of the current database (month_close_check.py CSV: Odoo - PGRE per company/month/account,
all accounts) and takes the candidates (classify.py DUPLICATE / CANCELLED_IN_PGRE that passed acct_check.py) one by one.
A candidate is accepted only if removing its lines does not increase |Odoo - PGRE| in any company/month/account cell it
touches (receivables and revenue included); accepted candidates update the running cells. A cancelled PGRE entry whose
content PGRE re-booked under other entries therefore fails here (Odoo's copy is then the only copy of that movement).

Duplicates proven at entry level (same PGRE number, lines equal to PGRE and to the bound copy) are passed as FORCED: they
are applied first without the test, because a true second copy must go even where other errors in the same cell pull
the other way (the cell then shows those other errors).
usage: python gate.py <odoo_moves.json> <mcc_before.csv> <candidate_ids.txt> <classify.csv> <out_ids.txt> <out_held.csv> [forced_ids.txt]
"""
import csv, json, re, sys
from collections import defaultdict

CO = {1: 'PARK RESIDENCY REAL ESTATE DEVELOPMENT LLC', 58: 'PARK GROUP INVESTMENT LLC',
      64: 'PARK HOMES INTERNATIONAL REAL ESTATE LLC', 65: 'PARK REAL ESTATE DEVELOPMENT LLC OPC',
      66: 'PBR REAL ESTATE DEVELOPMENT LLC OPC', 67: 'AIWA REAL ESTATE DEVELOPMENT LLC', 68: 'PARK INV PROPERTIES LLC'}
akey = lambda n: re.sub(r'\s+', ' ', (n or '').strip().lower())
O = {o['id']: o for o in json.load(open(sys.argv[1], encoding='utf-8'))}
cell = defaultdict(float)
for r in csv.DictReader(open(sys.argv[2])):
    cell[(r['company'], r['month'], r['account'])] = float(r['diff'])
cand = [int(x) for x in open(sys.argv[3]).read().split(',') if x]
cls = {int(r['odoo_move']): r['class'] for r in csv.DictReader(open(sys.argv[4], encoding='utf-8'))}
cand.sort(key=lambda i: (cls[i] != 'DUPLICATE', i))

forced = set(int(x) for x in open(sys.argv[7]).read().split(',') if x) if len(sys.argv) > 7 else set()
ok, held = [], []
for i in sorted(forced) + [i for i in cand if i not in forced]:
    o = O[i]
    eff = defaultdict(float)
    for name, bal, _ in (o['ls'] or []):
        eff[(CO[o['co']], o['date'][:7], akey(name))] += bal
    worse = [(k, cell[k], cell[k] - v) for k, v in eff.items() if abs(v) >= 0.005 and abs(cell[k] - v) > abs(cell[k]) + 0.005]
    if worse and i not in forced:
        k, b, a = max(worse, key=lambda w: abs(w[2]) - abs(w[1]))
        held.append([i, o['name'], cls[i], o['date'], o['amt'], len(worse), k[2], round(b, 2), round(a, 2)])
        continue
    for k, v in eff.items():
        cell[k] -= v
    ok.append(i)
open(sys.argv[5], 'w').write(','.join(map(str, ok)))
with open(sys.argv[6], 'w', newline='', encoding='utf-8') as f:
    w = csv.writer(f)
    w.writerow(['odoo_move', 'name', 'class', 'date', 'amount', 'cells_worse', 'worst_account', 'diff_before', 'diff_if_deleted'])
    w.writerows(held)
print('candidates', len(cand), '| accepted', len(ok), {c: sum(1 for i in ok if cls[i] == c) for c in ('DUPLICATE', 'CANCELLED_IN_PGRE')},
      '| held', len(held), {c: sum(1 for h in held if h[2] == c) for c in ('DUPLICATE', 'CANCELLED_IN_PGRE')})
