"""Read-only reconciliation score of sgc_mt_parkgroup against PGRE, entry level.

An entry is reconciled when Odoo holds it exactly as PGRE does: same company, date and lines (account name + amount).
Entries are compared as multisets of that shape, so two identical PGRE receipts need two Odoo entries.
  score PGRE side = PGRE posted entries with an identical Odoo entry / PGRE posted entries
  score Odoo side = Odoo posted entries with an identical PGRE entry / Odoo posted entries
Also amount-weighted (sum of line debits) and per company. Odoo-native installment invoices that PGRE does not hold
are counted against the Odoo side, shown separately.
usage: python recon_score.py <odoo_moves.json> <pgre.pkl> [out_unmatched.csv]
"""
import csv, json, pickle, re, sys
from collections import Counter, defaultdict
ODOO2PGRE = {1: 6, 58: 2, 64: 1, 65: 3, 66: 4, 67: 5, 68: 7}
ak = lambda n: re.sub(r'\s+', ' ', (n or '').strip().lower())


def onet(ls):
    """Owner rule 3 Dec: PRY admin fee = standard 5,250 less a discount line; PGRE books only the net fee."""
    ls = [(ak(a), round(b, 2)) for a, b in ls]
    d = sum(b for a, b in ls if a == 'admin fee discount')
    if not d:
        return ls
    ls = [x for x in ls if x[0] != 'admin fee discount']
    i = next(i for i, x in enumerate(ls) if x[0] == 'admin fee')
    ls[i] = ('admin fee', round(ls[i][1] + d, 2))
    return ls
O = json.load(open(sys.argv[1], encoding='utf-8'))
P = pickle.load(open(sys.argv[2], 'rb'))
acc = {i: ak(a['name']) for i, a in P['acc'].items()}
pl = defaultdict(list)
for l in P['lines']:
    if l['account_id']:
        pl[l['move_id'][0]].append((acc.get(l['account_id'][0]), round(l['balance'], 2)))
fp = lambda ls: tuple(sorted((a, b) for a, b in ls if abs(b) >= 0.005))
# SCOPE=mirror: leave out customer invoices/credit notes that are not fees, on both sides. Owner 13 Nov 2026: PGRE
# bills installments in advance, Odoo raises its own; the sync never copies them (sgc_pgre_sync specs.poll_domain).
import os
fee = lambda t, r: t == 'out_invoice' and re.search('fee|dld|oqood', r or '', re.I)
cust = lambda t, r: t in ('out_invoice', 'out_refund') and not fee(t, r)
mirror = os.environ.get('SCOPE') == 'mirror'
pk = {m['id']: (m['company_id'][0], m['date'], fp(pl[m['id']])) for m in P['moves'] if m['state'] == 'posted'
      and not (mirror and cust(m['move_type'], m['ref']))}
ok_ = {o['id']: (ODOO2PGRE.get(o['co']), o['date'], fp(onet((x[0], x[1]) for x in (o['ls'] or [])))) for o in O
       if not (mirror and cust(o['type'], o['ref']))}
pc, oc = Counter(pk.values()), Counter(ok_.values())
both = pc & oc
w = lambda k: sum(b for _, b in k[2] if b > 0)
mp = sum(both.values())
print('PGRE posted %d | matched %d = %.1f%% | by amount %.1f%%' % (len(pk), mp, 100 * mp / len(pk),
      100 * sum(w(k) * n for k, n in both.items()) / sum(w(k) * n for k, n in pc.items())))
print('Odoo posted %d | matched %d = %.1f%% | by amount %.1f%%' % (len(ok_), mp, 100 * mp / len(ok_),
      100 * sum(w(k) * n for k, n in both.items()) / sum(w(k) * n for k, n in oc.items())))
names = {1: 'PHI', 2: 'PGI', 3: 'PRED', 4: 'PBR', 5: 'AIWA', 6: 'PRES', 7: 'PINV'}
for c in sorted(names):
    p = sum(n for k, n in pc.items() if k[0] == c); o = sum(n for k, n in oc.items() if k[0] == c)
    b = sum(n for k, n in both.items() if k[0] == c)
    print('  %-5s PGRE %5d Odoo %5d matched %5d | %5.1f%% of PGRE, %5.1f%% of Odoo' % (names[c], p, o, b, 100 * b / max(p, 1), 100 * b / max(o, 1)))
if len(sys.argv) > 3:
    left_p, left_o = pc - oc, oc - pc
    with open(sys.argv[3], 'w', newline='', encoding='utf-8') as f:
        wr = csv.writer(f); wr.writerow(['side', 'company', 'date', 'count', 'lines'])
        for side, cnt in (('PGRE only', left_p), ('Odoo only', left_o)):
            for k, n in cnt.items():
                wr.writerow([side, names.get(k[0], k[0]), k[1], n, '; '.join('%s %.2f' % x for x in k[2])])
