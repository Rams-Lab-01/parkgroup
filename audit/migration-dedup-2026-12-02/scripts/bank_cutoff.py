"""Read-only: closing balance at a cut-off of the bank/cash accounts in the validated 31-Oct proof, Odoo vs PGRE.
usage: python bank_cutoff.py <odoo_moves.json> <pgre.pkl> <proof.xlsx> [cutoff=2026-10-31]
"""
import json, pickle, re, sys
from collections import defaultdict
import openpyxl

O = json.load(open(sys.argv[1], encoding='utf-8')); P = pickle.load(open(sys.argv[2], 'rb'))
cut = sys.argv[4] if len(sys.argv) > 4 else '2026-10-31'
ak = lambda n: re.sub(r'\s+', ' ', (n or '').strip().lower())
acc = {i: ak(a['name']) for i, a in P['acc'].items()}
scope = {}
for r in openpyxl.load_workbook(sys.argv[3], read_only=True)['LIVE OCT GL'].iter_rows(min_row=2, values_only=True):
    if r[4] and r[0] != 'CASH':
        scope[acc[int(r[4])]] = r[0]
pm = {m['id']: m for m in P['moves']}
p, o = defaultdict(float), defaultdict(float)
for l in P['lines']:
    m = pm[l['move_id'][0]]
    if l['account_id'] and m['state'] == 'posted' and m['date'] <= cut and acc[l['account_id'][0]] in scope:
        p[scope[acc[l['account_id'][0]]]] += l['balance']
for m in O:
    if m['date'] <= cut:
        for a, b, t in m['ls'] or []:
            if ak(a) in scope:
                o[scope[ak(a)]] += b
bad = 0
for s in sorted(set(scope.values())):
    d = round(o[s] - p[s], 2); bad += abs(d) > 0.005
    print('%-15s Odoo %16s  PGRE %16s  %s' % (s, '{:,.2f}'.format(o[s]), '{:,.2f}'.format(p[s]), 'EQUAL' if abs(d) < 0.005 else 'DIFF %s' % '{:,.2f}'.format(d)))
print('accounts differing at', cut, ':', bad)
