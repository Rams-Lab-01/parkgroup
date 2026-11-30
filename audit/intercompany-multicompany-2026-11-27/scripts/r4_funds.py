"""The 41 PGRE FUNDS sheet accounts: Odoo vs PGRE now and after the R4 decisions, with the residual by line status."""
import csv, collections, re
norm = lambda s: re.sub(r'[^a-z0-9]', '', (s or '').lower())
F = list(csv.DictReader(open('evidence/funds_compare_20261127.csv', encoding='utf-8')))
G = {(r['when'], r['company'], norm(r['account'])): r for r in csv.DictReader(open('evidence/r4_groups.csv', encoding='utf-8'))}
S = list(csv.DictReader(open('evidence/r4_sgc_lines.csv', encoding='utf-8')))
P = list(csv.DictReader(open('evidence/r4_pgre_lines.csv', encoding='utf-8')))
res = collections.defaultdict(lambda: collections.Counter())
for s in S:
    if s['move_decision'] in ('REVIEW', 'KEEP_ODOO_SCHEDULE'):
        res[(s['company'], norm(s['account']))][s['move_decision'] + ':' + s['status']] += round(float(s['balance']), 2)
for p in P:
    if p['move_decision'] in ('REVIEW', 'PGRE_INVOICE'):
        res[(p['odoo_company'], norm(p['account']))]['PGRE ' + p['move_decision'] + ':' + p['status']] -= round(float(p['balance']), 2)
ok = {'31oct': 0, 'live': 0}
rows = []
for f in F:
    k = (f['company'], norm(f['name_pgre']))
    a, b = G.get(('31oct',) + k), G.get(('live',) + k)
    for w, g in (('31oct', a), ('live', b)):
        if g and abs(float(g['diff_after'])) < 0.01: ok[w] += 1
    rows.append((f['pgre_account'], f['name_pgre'][:32], f['company'], a and a['diff_now'], a and a['diff_after'], b and b['diff_after'],
                 dict((k2, round(v, 2)) for k2, v in res[k].items() if abs(v) > 0.005)))
for r in rows:
    print(f'{r[0]:>5} {r[1]:32} {r[2]:>2} now {float(r[3] or 0):>14,.2f} after31 {float(r[4] or 0):>12,.2f} afterlive {float(r[5] or 0):>12,.2f} {r[6] if abs(float(r[5] or 0))>0.005 else ""}')
print('agree after decisions:', ok, 'of', len(F))
