"""Read-only planner for round 7 (2 Dec 2026), built from PGRE's own bank-recon register findings.

Unit CASH-AJ: Odoo booked PGRE's replacement entries on 'Cash - Aj' while PGRE uses 'Cash- AJ' (pair by name), and still
holds 7 PGI entries PGRE cancelled (register: cancel / to be reversed). Unit per PINV group: entries equal to PGRE except
the old commission account names; their reconciled payable lines move with every line they are matched to (one target
per reconciliation group). Every unit passes the month gate: no company/month/account cell moves away from PGRE.
usage: python round7_plan.py <dir with pgre_fresh.pkl, odoo_moves_final.json, pairs.json, r7_lines.txt>  -> r7_plan.json
"""
import json, pickle, re, sys
from collections import defaultdict

D = sys.argv[1]
ak = lambda n: re.sub(r'\s+', ' ', (n or '').strip().lower())
ODOO2PGRE = {1: 6, 58: 2, 64: 1, 65: 3, 66: 4, 67: 5, 68: 7}
LOCK = {58: '2023-10-31', 65: '2024-05-31', 68: '2025-07-31'}
P = pickle.load(open(D + '/pgre_fresh.pkl', 'rb'))
mv = {m['id']: m for m in P['moves']}
pacc = {i: ak(a['name']) for i, a in P['acc'].items()}
pcell = defaultdict(float)
for l in P['lines']:
    m = mv[l['move_id'][0]]
    if l['account_id'] and m['state'] == 'posted':
        pcell[(m['company_id'][0], m['date'][:7], pacc[l['account_id'][0]])] += l['balance']
L, E, A = {}, defaultdict(set), defaultdict(list)
for r in open(D + '/r7_lines.txt', encoding='utf-8'):
    f = r.rstrip('\n').split('|')
    if f[0] == 'L':
        L[int(f[1])] = dict(id=int(f[1]), move=int(f[2]), co=int(f[3]), date=f[4], acc=int(f[5]), an=f[6], bal=float(f[7]),
                          stmt=int(f[10]), pay=int(f[11]))
    elif f[0] == 'P':
        a, b = int(f[1]), int(f[2]); E[a].add(b); E[b].add(a)
    else:
        A[(int(f[3]), f[2])].append(int(f[1]))
accname = {i: n for (c, n), ids in A.items() for i in ids}
ML = defaultdict(list)
for l in L.values():
    ML[l['move']].append(l)
ocell = defaultdict(float)
for l in L.values():
    ocell[(ODOO2PGRE[l['co']], l['date'][:7], l['an'])] += l['bal']
nused = defaultdict(int)
for l in L.values():
    nused[l['acc']] += 1


def target(co, name):
    ids = A.get((co, name), [])
    if len(ids) > 1:  # same-name twins: the one in use
        ids = sorted(ids, key=lambda i: nused[i], reverse=True)[:1]
    return ids[0] if ids else None


O = {o['id']: o for o in json.load(open(D + '/odoo_moves_final.json', encoding='utf-8'))}
norm = lambda s: re.sub(r'\s*\[.*?\]$', '', s or '')
units = []
# CASH-AJ
dele_names = ['MISC/2024/08/0014', 'MISC/2024/11/0017', 'MISC/2024/11/0026', 'MISC/2025/07/0002', 'MISC/2025/01/0001',
              'MISC/2025/08/0039', 'MISC/2025/12/0014']
import os
CASHAJ = os.environ.get('CASHAJ', '1') == '1'   # round 7 only; applied 2 Dec, run round 8 with CASHAJ=0
dele = [i for i, o in O.items() if o['co'] == 58 and o['name'].endswith('[PGI]') and norm(o['name']) in dele_names]
assert len(dele) == 7 or not CASHAJ, dele
for i in (dele if CASHAJ else []):
    pn = [m for m in P['moves'] if m['name'] == norm(O[i]['name']) and m['company_id'][0] == 2]
    assert pn and all(m['state'] == 'cancel' for m in pn), (O[i]['name'], [m['state'] for m in pn])
    assert not any(E.get(l['id']) for l in ML[i]), ('reconciled', O[i]['name'])
for co in ((58, 65) if CASHAJ else ()):
    frm, to = target(co, 'cash - aj'), target(co, 'cash- aj')
    units.append(dict(name='CASH-AJ co %d' % co, moves={l['id']: to for l in L.values() if l['acc'] == frm},
                      delete=dele if co == 58 else []))
# PINV groups
skipped = defaultdict(set)
plan = {}
for p, o, d in json.load(open(D + '/pairs.json')):
    if O[o]['co'] != 68:
        continue
    mp = dict(map(tuple, d))
    if norm(mv[p]['name']) != norm(O[o]['name']):
        skipped['number differs'].add(o); continue
    if not all('commission' in a or a == 'pdc issued' for a in mp):
        skipped['not a commission rename'].add(o); continue
    if O[o]['date'] <= LOCK[68]:
        skipped['locked'].add(o); continue
    t = {l['id']: target(68, mp[l['an']]) for l in ML[o] if l['an'] in mp}
    if None in t.values():
        skipped['PGRE account missing in Odoo'].add(o); continue
    plan.update(t)
import os
EXT = os.environ.get('EXT') == '1'
pstate = defaultdict(set)
for m in P['moves']:
    pstate[(m['company_id'][0], m['name'])].add(m['state'])
pg_cancelled = {i for i, o in O.items() if o['co'] == 68 and pstate.get((7, norm(o['name']))) == {'cancel'}}
# FORCE_DEL (round 8): entries proven wrong by the bank (PGRE = bank, validated 31 Oct) are deleted unconditionally,
# first; their former matches are then judged group by group like any other.
FORCE = {int(x) for x in os.environ.get('FORCE_DEL', '').split(',') if x}
pg_cancelled |= FORCE
if FORCE:
    units.append(dict(name='FORCED DELETE (bank proof)', moves={}, delete=sorted(FORCE), forced=True))
seen = set()
for lid in list(plan):
    if lid in seen:
        continue
    g, todo = set(), [lid]
    while todo:
        x = todo.pop()
        if x not in g:
            g.add(x); todo.extend(E.get(x, ()))
    seen |= g
    # EXT=1: an entry in the group that PGRE cancelled is deleted, not moved (only when it has no other matches)
    gone = {L[x]['move'] for x in g if L[x]['move'] in pg_cancelled} if EXT else set()
    if gone - FORCE and any(y not in g for m in gone for l in ML[m] for y in E.get(l['id'], ())):
        skipped['cancelled entry also matched elsewhere'] |= {L[x]['move'] for x in g}; continue
    g = {x for x in g if L[x]['move'] not in gone}
    tg = {plan[x] for x in g if x in plan}
    moves = {L[x]['move'] for x in g}
    bad = None
    if len(tg) != 1: bad = 'group has two targets'
    elif len({L[x]['acc'] for x in g}) != 1: bad = 'group spans two accounts'
    elif any(L[x]['co'] != 68 or L[x]['date'] <= LOCK[68] for x in g): bad = 'group reaches a locked month'
    elif any(L[x]['stmt'] for x in g): bad = 'group reaches a bank statement line'
    if bad:
        skipped[bad] |= moves; continue
    t = tg.pop()
    mvl = {x: t for x in g}  # an entry's other renamed lines come in their own group; units sharing an entry merge below
    units.append(dict(name='PINV ' + ','.join(sorted(norm(O[m]['name']) for m in moves if m in O)), moves=mvl,
                      delete=sorted(gone - FORCE)))
# merge units that share an entry
merged = []
for u in units:
    ms = {L[x]['move'] for x in u['moves']} | set(u['delete'])
    for v in merged:
        if v['_m'] & ms:
            v['moves'].update(u['moves']); v['delete'] = sorted(set(v['delete']) | set(u['delete']))
            v['_m'] |= ms; v['name'] += ' + ' + u['name']; break
    else:
        u['_m'] = ms; merged.append(u)
# a pair entry whose renamed lines are not all planned (a group was skipped) is dropped whole
ok_units = []
for u in merged:
    if any(l['id'] in plan and l['id'] not in u['moves'] for m in u['_m'] for l in ML[m]):
        skipped['entry split across a skipped group'] |= u['_m']; continue
    ok_units.append(u)
# month gate
accepted, held = [], []
for u in ok_units:
    delta = defaultdict(float)
    for x, t in u['moves'].items():
        l = L[x]; c = ODOO2PGRE[l['co']]; mth = l['date'][:7]
        delta[(c, mth, l['an'])] -= l['bal']; delta[(c, mth, accname[t])] += l['bal']
    for m in u['delete']:
        for l in ML[m]:
            delta[(ODOO2PGRE[l['co']], l['date'][:7], l['an'])] -= l['bal']
    worse = [k for k, v in delta.items() if abs(ocell[k] + v - pcell[k]) > abs(ocell[k] - pcell[k]) + 0.005]
    if u.get('forced'):
        print('forced unit: cells worse', len(worse), sorted(worse)[:8])
        worse = []
    if worse:
        held.append((u['name'], worse[:3])); continue
    for k, v in delta.items():
        ocell[k] += v
    accepted.append(u)
print('units accepted', len(accepted), '| held by month gate', len(held))
for h in held:
    print('  held:', h[0][:90], h[1])
print('skipped before gate (entries):', {k: len(v) for k, v in skipped.items()})
json.dump([dict(name=u['name'], moves={str(k): v for k, v in u['moves'].items()}, delete=u['delete'],
                frm={str(k): L[k]['acc'] for k in u['moves']}) for u in accepted], open(D + '/r7_plan.json', 'w'))
print('lines to move', sum(len(u['moves']) for u in accepted), '| entries to delete', sum(len(u['delete']) for u in accepted))
