"""What changed in PGRE (read-only) on the funds-position accounts since the 24 Nov 07:44 UTC baseline snapshot, and who.
Baseline = posted lines read at 24 Nov 07:44 UTC (pickle saved then). Compares line by line with posted lines now.
usage: python since_baseline.py <baseline pgre.pkl> <out.csv>
"""
import csv, os, pickle, sys
from collections import defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ro import call

ACC = {4641: 'PBR1_UBL', 4642: 'PBR1_FAB', 4259: 'PBR2_MSHQ', 6510: 'PRY_UBL', 6504: 'PH_UBL', 717: 'Cash Account',
       2375: 'PGI_MSHQ_OPS', 2165: 'PGI_MSHQ_USD', 2206: 'Cash_PGS_HO'}
CTX = {'allowed_company_ids': [1, 2, 3, 4, 5, 6, 7]}
base = pickle.load(open(sys.argv[1], 'rb'))[1]
base = {int(r.id): r for r in base.itertuples() if int(r.account_id) in ACC}
F = ['move_id', 'account_id', 'balance', 'date', 'parent_state', 'create_date', 'create_uid', 'write_uid', 'write_date']
now = {l['id']: l for l in call('account.move.line', 'search_read', [('account_id', 'in', list(ACC)), ('parent_state', '=', 'posted')], F, context=CTX)}
gone = [i for i in base if i not in now]
cur = {l['id']: l for l in call('account.move.line', 'search_read', [('id', 'in', gone)], F, context=CTX)} if gone else {}
rows = []
for i in now.keys() - base.keys():
    l = now[i]
    rows.append([ACC[l['account_id'][0]], l['move_id'][1], l['date'], l['balance'], 'added (posted after baseline)', l['balance'],
                 l['create_uid'][1], l['create_date'], l['write_uid'][1], l['write_date'], i])
for i in gone:
    b, l = base[i], cur.get(i)
    rows.append([ACC[int(b.account_id)], b.move_id_n, str(b.date), b.balance,
                 f"removed (now {l['parent_state']})" if l else 'removed (line deleted)', -b.balance,
                 b.create_uid_n, '', l['write_uid'][1] if l else '?', l['write_date'] if l else '', i])
for i in now.keys() & base.keys():
    l, b = now[i], base[i]
    if abs(l['balance'] - b.balance) > 0.004 or l['account_id'][0] != int(b.account_id) or str(l['date']) != str(b.date):
        rows.append([ACC[l['account_id'][0]], l['move_id'][1], f"{b.date} -> {l['date']}", l['balance'], f'edited (was {b.balance})',
                     round(l['balance'] - b.balance, 2), l['create_uid'][1], l['create_date'], l['write_uid'][1], l['write_date'], i])
rows.sort(key=lambda r: (r[0], str(r[9])))
with open(sys.argv[2], 'w', newline='', encoding='utf-8') as f:
    w = csv.writer(f)
    w.writerow(['Account', 'Entry', 'Entry date', 'Amount', 'What happened', 'Effect on balance', 'Created by', 'Created (UTC)',
                'Changed by', 'Changed (UTC)', 'Line ID'])
    w.writerows(rows)
eff, byu, n = defaultdict(float), defaultdict(float), defaultdict(int)
for r in rows:
    eff[r[0]] += r[5]; k = (r[8], r[4].split(' (')[0]); byu[k] += r[5]; n[k] += 1
bb = defaultdict(float)
for b in base.values(): bb[ACC[int(b.account_id)]] += b.balance
nb = defaultdict(float)
for l in now.values(): nb[ACC[l['account_id'][0]]] += l['balance']
print(f"{'account':14} {'baseline':>15} {'now':>15} {'change':>14} {'explained':>14}")
for a in ACC.values():
    print(f'{a:14} {bb[a]:>15,.2f} {nb[a]:>15,.2f} {nb[a]-bb[a]:>14,.2f} {eff[a]:>14,.2f}')
print(f"{'TOTAL':14} {sum(bb.values()):>15,.2f} {sum(nb.values()):>15,.2f} {sum(nb.values())-sum(bb.values()):>14,.2f} {sum(eff.values()):>14,.2f}")
print('by user:')
for k in sorted(byu, key=lambda k: -abs(byu[k])):
    print(f'  {k[0]:20} {k[1]:10} lines {n[k]:4}  effect {byu[k]:>15,.2f}')
