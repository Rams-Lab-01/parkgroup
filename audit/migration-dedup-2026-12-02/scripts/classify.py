"""Read-only: classify every posted Odoo journal entry loaded by the 9 Oct 2026 migration against PGRE (the source).

usage: python classify.py <odoo_moves.json> <pgre.pkl> <out.csv>
  odoo_moves.json = export.sql output (posted Odoo moves, lines, PGRE bindings)
  pgre.pkl        = pgre_export.py output (all PGRE moves in any state, posted lines, payments)

A migrated entry (created 8-10 Oct, no sync binding) is matched to its PGRE original by
  1. its legacy number: the name without the company tag, the 'Old Name:' in its ref, or a PGRE entry whose ref says
     'Was <number>' / 'Moved from <number>' (PGRE renamed MISC to BR/BP/CR/CP), and
  2. the same amount (amount_total to the cent) and, when the tag names one, the same PGRE company.
Without a number match, a PGRE entry with the same company, date and the same set of line amounts is taken.

Classes:
  CANCELLED_IN_PGRE  the PGRE original exists but is not posted (cancel/draft): Odoo must not hold it posted
  DUPLICATE          the PGRE original is posted and Odoo already holds it through a sync binding (another move), or an
                     earlier migrated move took the same original: this one is a second copy
  KEEP               single Odoo copy of a posted PGRE entry (LINES_DIFFER flags a copy whose lines do not agree)
  NO_SOURCE          nothing in PGRE by number or by content: listed for review, never deleted automatically
"""
import csv, json, pickle, re, sys
from collections import Counter, defaultdict

TAGS = {'PHI': 1, 'PGI': 2, 'PRED': 3, 'PBR': 4, 'AIWA': 5, 'PRES': 6, 'PINV': 7}
O = json.load(open(sys.argv[1], encoding='utf-8'))
P = pickle.load(open(sys.argv[2], 'rb'))
pm = {m['id']: m for m in P['moves']}
odoo = {o['id']: o for o in O}
pay_move = {p['id']: p['move_id'][0] for p in P['pays'] if p['move_id']}
plines = defaultdict(list)
for l in P['lines']:
    plines[l['move_id'][0]].append(round(l['balance'], 2))
fp = lambda bals: tuple(sorted(round(b, 2) for b in bals if abs(b) >= 0.005))

# PGRE indexes: by name, by number quoted in ref, by (date, |amount|)
by_name, by_ref, by_amt = defaultdict(list), defaultdict(list), defaultdict(list)
NUM = re.compile(r'\b([A-Z][A-Za-z0-9]*/\d{4}/(?:\d{2}/)?\d{3,5})\b')
for m in P['moves']:
    by_name[m['name']].append(m)
    for n in NUM.findall(m['ref'] or ''):
        by_ref[n].append(m)
    by_amt[(m['date'], round(abs(m['amount_total'] or 0), 2))].append(m)

# PGRE entry -> Odoo moves bound to it
bound_to = defaultdict(list)
for o in O:
    for k, pid, st in (o['b'] or []):
        pg = pid if k == 'm' else pay_move.get(pid)
        if pg:
            bound_to[pg].append(o['id'])


def tag_of(o):
    for s in (o['name'] or '', o['ref'] or ''):
        t = re.search(r'\[([A-Z0-9]+)\]', s)
        if t and t.group(1) in TAGS:
            return TAGS[t.group(1)]
    return None


def legacy(o):
    names = {re.sub(r'\s*\[\w+\]$', '', o['name'] or '').strip()}
    names |= set(re.findall(r'Old Name:\s*(\S+)', o['ref'] or ''))
    return {n for n in names if n and n != '/'}


taken = {}
rows = []
mig = [o for o in O if not o['b'] and '2026-10-08' <= (o['cd'] or '') <= '2026-10-10']
for o in sorted(mig, key=lambda o: o['id']):
    co, amt = tag_of(o), round(abs(o['amt'] or 0), 2)
    ofp = fp(x[1] for x in (o['ls'] or []))
    ok = lambda m: (co is None or m['company_id'][0] == co) and round(abs(m['amount_total'] or 0), 2) == amt
    cands, how = [], ''
    for n in legacy(o):
        c = [m for m in by_name.get(n, []) + by_ref.get(n, []) if ok(m)]
        if c:
            cands, how = c, 'number ' + n
            break
    if not cands:
        c = [m for m in by_amt.get((o['date'], amt), []) if (co is None or m['company_id'][0] == co)
             and m['state'] == 'posted' and fp(plines[m['id']]) == ofp]
        if c:
            cands, how = c, 'content'
    if len(cands) > 1:   # a posted original (e.g. renamed MISC -> BP) wins over a cancelled one; then same date
        cands.sort(key=lambda m: (m['state'] != 'posted', m['date'] != o['date'], m['id']))
    p = cands[0] if cands else None
    if not p:
        cls, twin, note = 'NO_SOURCE', '', ''
    elif p['state'] != 'posted':
        cls, twin, note = 'CANCELLED_IN_PGRE', '', p['state']
    elif [x for x in bound_to.get(p['id'], []) if x != o['id']]:
        cls, twin, note = 'DUPLICATE', bound_to[p['id']][0], 'bound copy'
    elif p['id'] in taken:
        cls, twin, note = 'DUPLICATE', taken[p['id']], 'earlier migrated copy'
    else:
        taken[p['id']] = o['id']
        cls, twin = 'KEEP', ''
        note = '' if fp(plines[p['id']]) == ofp else 'LINES_DIFFER'
    x_eq = bool(p) and p['state'] == 'posted' and fp(plines[p['id']]) == ofp
    t_eq = bool(twin) and bool(p) and fp(x[1] for x in (odoo[twin]['ls'] or [])) == fp(plines[p['id']])
    rows.append([o['id'], o['name'], (o['ref'] or '')[:80], o['date'], o['co'], o['j'], o['amt'], cls, how,
                 p and p['id'], p and p['name'], p and p['state'], p and p['date'], p and p['amount_total'],
                 p and p['company_id'][1], twin, note, len(cands), x_eq, t_eq if twin else ''])

with open(sys.argv[3], 'w', newline='', encoding='utf-8') as f:
    w = csv.writer(f)
    w.writerow(['odoo_move', 'name', 'ref', 'date', 'company', 'journal', 'amount', 'class', 'matched_by', 'pgre_id',
                'pgre_name', 'pgre_state', 'pgre_date', 'pgre_amount', 'pgre_company', 'odoo_twin', 'note', 'candidates',
                'lines_equal_pgre', 'twin_lines_equal_pgre'])
    w.writerows(rows)
c = Counter(r[7] for r in rows)
print('migrated unbound posted moves', len(mig), dict(c))
print('KEEP with LINES_DIFFER', sum(1 for r in rows if r[16] == 'LINES_DIFFER'))
print('ambiguous (more than one PGRE candidate)', Counter(r[7] for r in rows if r[17] > 1))
print('DUPLICATE: copy lines = PGRE', Counter(r[18] for r in rows if r[7] == 'DUPLICATE'),
      '| kept twin lines = PGRE', Counter(r[19] for r in rows if r[7] == 'DUPLICATE'), '| how', Counter(r[16] for r in rows if r[7] == 'DUPLICATE'))
print('CANCELLED matched by', Counter(r[8].split()[0] for r in rows if r[7] == 'CANCELLED_IN_PGRE'),
      'same date', Counter(r[3] == r[12] for r in rows if r[7] == 'CANCELLED_IN_PGRE'), 'states', Counter(r[11] for r in rows if r[7] == 'CANCELLED_IN_PGRE'))
