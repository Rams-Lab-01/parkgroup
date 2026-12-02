"""Read-only plan: move Odoo lines onto the account PGRE uses, for entries that equal a PGRE entry except account names.

Pairs an unmatched Odoo entry with an unmatched PGRE entry of the same company, date and line amounts. The lines that
differ are aligned by amount; each must have exactly one candidate, and the target is the one active Odoo account of
that company whose name equals PGRE's account name. An entry is fixable only when every differing line is:
unambiguous, has a target account, is not reconciled (moving it would break the match), and is not a fee line (owner:
fees stay on Sales Account, 8 Nov). After the move the entry equals PGRE exactly.
A pair also needs identity, not only equal amounts: the Odoo entry is bound to that PGRE entry by the sync, or carries
its number (Odoo name without company tag / 'Old Name:' = PGRE name, or PGRE ref 'Was <Odoo legacy name>').
usage: python reaccount_plan.py <odoo_lines.json> <pgre.pkl> <odoo_accounts.csv> <out_plan.csv> <odoo_moves.json>
"""
import csv, json, os, pickle, re, sys
ALLOW = os.environ.get('ALLOW_REC') == '1'                  # 1 = plan reconciled lines too (for reaccount_reconciled.py)
from collections import Counter, defaultdict
ODOO2PGRE = {1: 6, 58: 2, 64: 1, 65: 3, 66: 4, 67: 5, 68: 7}
N = {1: 'PHI', 2: 'PGI', 3: 'PRED', 4: 'PBR', 5: 'AIWA', 6: 'PRES', 7: 'PINV'}
ak = lambda n: re.sub(r'\s+', ' ', (n or '').strip().lower())
O = json.load(open(sys.argv[1], encoding='utf-8'))
P = pickle.load(open(sys.argv[2], 'rb'))
acc_by = defaultdict(list)                                  # (odoo company, name) -> account ids
atype = {}
for co, aid, name, typ, rec in csv.reader(open(sys.argv[3], encoding='utf-8')):
    acc_by[(int(co), ak(name))].append(int(aid))
    atype[int(aid)] = (typ, rec == 't')
pacc = {i: ak(a['name']) for i, a in P['acc'].items()}
pl = defaultdict(list)
for l in P['lines']:
    if l['account_id']:
        pl[l['move_id'][0]].append((pacc.get(l['account_id'][0]), round(l['balance'], 2)))
pmco = {m['id']: m['company_id'][0] for m in P['moves']}
ptype = defaultdict(set)                                    # (PGRE company, account name) -> account types PGRE posts on
for l in P['lines']:
    if l['account_id']:
        ptype[(pmco.get(l['move_id'][0]), pacc.get(l['account_id'][0]))].add(P['acc'][l['account_id'][0]]['account_type'])
fp = lambda ls: tuple(sorted((a, b) for a, b in ls if abs(b) >= 0.005))
amt = lambda k: tuple(sorted(b for _, b in k))
pe = Counter((m['company_id'][0], m['date'], fp(pl[m['id']])) for m in P['moves'] if m['state'] == 'posted')
okey = lambda o: (ODOO2PGRE.get(o['co']), o['date'], fp((x[2], x[3]) for x in (o['ls'] or [])))
oe = Counter(okey(o) for o in O)
left_p = pe - oe
left_o = defaultdict(list)                                    # unmatched Odoo entries by (company, date, amounts)
spare = oe - pe
for o in O:
    k = okey(o)
    if spare[k] > 0:
        spare[k] -= 1
        left_o[(k[0], k[1], amt(k[2]))].append(o)

OM = {o['id']: o for o in json.load(open(sys.argv[5], encoding='utf-8'))}
pay_move = {p['id']: p['move_id'][0] for p in P['pays'] if p['move_id']}
pmv = {m['id']: m for m in P['moves']}


def same_doc(o, pid):
    m = OM[o['id']]
    for k, x, st in (m['b'] or []):
        if (x if k == 'm' else pay_move.get(x)) == pid:
            return True
    pm = pmv[pid]
    legacy = {re.sub(r'\s*\[\w+\]$', '', m['name'] or '').strip()} | set(re.findall(r'Old Name:\s*(\S+)', m['ref'] or ''))
    return bool(legacy & {pm['name']}) or any(re.search(r'(Was|Moved from)\s+' + re.escape(l) + r'(?![\w/])', pm['ref'] or '') for l in legacy if l)


pids = defaultdict(list)
for m in P['moves']:
    if m['state'] == 'posted':
        pids[(m['company_id'][0], m['date'], fp(pl[m['id']]))].append(m['id'])
plan, res, byco = [], Counter(), defaultdict(Counter)
for pk, n in left_p.items():
    for _ in range(n):
        cands = left_o.get((pk[0], pk[1], amt(pk[2])))
        if not cands:
            continue
        hit = [(c, pid) for c in cands for pid in pids[pk] if same_doc(c, pid)]
        # UNIQUE_CONTENT=1: no number or binding links them, but each is the only candidate on its side
        if not hit and os.environ.get('UNIQUE_CONTENT') == '1' and len(cands) == 1 and len(pids[pk]) == 1                 and left_p[pk] == 1:
            hit = [(cands[0], pids[pk][0])]
        if not hit:
            res['same amounts, no shared identity'] += 1
            byco[N[pk[0]]]['same amounts, no shared identity'] += 1
            continue
        o, pid = hit[0]
        cands.remove(o); pids[pk].remove(pid)
        oc = Counter((x[2], x[3]) for x in o['ls'] if abs(x[3]) >= 0.005)
        pc = Counter(pk[2])
        od, pd = list((oc - pc).elements()), list((pc - oc).elements())
        moves, why = [], ''
        for name, b in od:
            tgt = [p for p in pd if p[1] == b]
            if len({t[0] for t in tgt}) != 1:
                why = 'ambiguous'; break
            pd.remove(tgt[0])
            lines = [x for x in o['ls'] if x[2] == name and x[3] == b and x[0] not in {m[0] for m in moves}]
            line = lines[0]
            to = acc_by.get((o['co'], tgt[0][0]), [])
            if len(to) > 1:   # same-name twins (migration copies): keep the one of PGRE's account type, if that is unique
                pt = ptype.get((pk[0], tgt[0][0]), set())
                if len(pt) == 1:
                    same = [t for t in to if atype[t][0] in pt]
                    cash = lambda ty: ty in ('asset_cash', 'liability_credit_card')
                    to = same or [t for t in to if cash(atype[t][0]) == cash(next(iter(pt)))]
            if 'fee' in tgt[0][0] or 'fee' in name:
                why = 'fee line (owner rule)'; break
            if len(to) != 1:
                why = 'no such account in Odoo company' if not to else 'account name not unique'; break
            if line[4] and not ALLOW:
                why = 'line is reconciled'; break
            # OUTSTANDING_OK=1: a payment parked on Outstanding Receipts/Payments while PGRE posts it to the bank/cash
            # account itself (PGRE journals have no outstanding account) may move to that account if still open.
            out_ok = os.environ.get('OUTSTANDING_OK') == '1' and name.startswith('outstanding') and not line[4]                 and atype[to[0]][0] == 'asset_cash' and OM[o['id']].get('pay')
            if not out_ok and ('cash' in atype.get(line[1], ('',))[0] or 'cash' in atype[to[0]][0]):
                why = 'bank/cash line (balances already = PGRE; likely a duplicate)'; break
            moves.append((line[0], line[1], to[0], name, tgt[0][0], atype[to[0]][1], bool(line[4])))
        res[why or 'fixable'] += 1
        byco[N[pk[0]]][why or 'fixable'] += 1
        if not why:
            plan += [(o['id'], o['name'], o['date'], o['co']) + m for m in moves]
with open(sys.argv[4], 'w', newline='', encoding='utf-8') as f:
    w = csv.writer(f)
    w.writerow(['move_id', 'move', 'date', 'company', 'line_id', 'from_account', 'to_account', 'from_name', 'to_name', 'to_reconcile', 'is_reconciled'])
    w.writerows(plan)
print(dict(res))
for c, v in sorted(byco.items()):
    print('  ', c, dict(v))
print('lines to move', len(plan), '| entries', len({p[0] for p in plan}))
print('top moves', Counter((p[7], p[8]) for p in plan).most_common(12))
