"""Independent check after the move: every safe-set entry re-read from PGRE (read calls only)
and compared with the dump taken before any change."""
import json, sys, collections, os
sys.argv = ['x']
from mover import call, target, MOVES
from classify import L
ids = json.load(open(os.environ.get('IDS', 'safe_ids.json')))
live = {}
for n in range(0, len(ids), 200):
    for m in call('account.move', 'read', ids[n:n+200], fields=['name', 'state', 'journal_id', 'ref', 'date']): live[m['id']] = m
lines = {}
for n in range(0, len(ids), 200):
    for l in call('account.move.line', 'search_read', [('move_id', 'in', ids[n:n+200])], fields=['move_id', 'account_id', 'debit', 'credit', 'partner_id', 'date']):
        lines[l['id']] = l
res = collections.Counter(); problems = []
for i in ids:
    t, _ = target(i); m = live[i]; old = MOVES[i]
    same = all(l['id'] in lines and (lines[l['id']]['account_id'][0], lines[l['id']]['debit'], lines[l['id']]['credit'], lines[l['id']]['partner_id'], lines[l['id']]['date']) ==
               (l['account_id'][0], l['debit'], l['credit'], l['partner_id'], l['date']) for l in L[i]) and \
           sum(1 for l in lines.values() if l['move_id'][0] == i) == len(L[i])
    if not t: st = 'not moved (no Interbank journal)' if m['journal_id'][1] == 'Journal Voucher' and m['name'] == old['name'] else 'UNEXPECTED'
    elif m['state'] == 'posted' and m['journal_id'][0] == t['id'] and m['ref'] and m['ref'].startswith(f"Was {old['name']}") and m['date'] == old['date'] and m['name'] != old['name']: st = 'moved OK'
    elif m['journal_id'][1] == 'Journal Voucher' and m['name'] == old['name']: st = 'not moved'
    else: st = 'UNEXPECTED'
    if not same: st += ' + LINES CHANGED'
    res[st] += 1
    if st != 'moved OK' and not st.startswith('not moved (no'): problems.append((i, old['name'], m['name'], m['state'], m['journal_id'][1], st))
print(dict(res)); print('problems', len(problems)); [print(' ', p) for p in problems[:30]]
