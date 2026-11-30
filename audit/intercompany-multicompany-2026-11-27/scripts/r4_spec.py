"""Build the R4 apply spec from the matcher's evidence (r4_sgc_lines.csv / r4_pgre_lines.csv). Reads PGRE (read-only) for
the partner ids and refs of the entries to copy. Usage: python r4_spec.py <workdir>  ->  <workdir>/r4_spec.json"""
import collections, csv, json, sys
sys.path.insert(0, r'C:\Parkgroup Data\audit\pgre-funds-gsheet-2026-11-24\scripts')
import ro

W = sys.argv[1]
EV = sys.argv[2] if len(sys.argv) > 2 else r'C:\Parkgroup Data\audit\intercompany-multicompany-2026-11-27\evidence'
S = list(csv.DictReader(open(f'{EV}/r4_sgc_lines.csv', encoding='utf-8')))
P = list(csv.DictReader(open(f'{EV}/r4_pgre_lines.csv', encoding='utf-8')))
pl = {p['pgre_line']: p for p in P}
CANCEL = {'CANCEL_PGRE_NOT_POSTED', 'CANCEL_DUP', 'MOVE_CO', 'RESYNC', 'CANCEL_MIG_BUNDLE', 'REPLACE', 'CANCEL_DUP_PAYMENT',
          'CANCEL_DUP_WRONG_CO', 'REVERSE_AR_PLUG', 'REVERSE_AGENCY', 'MOVE_TO_OWNER'}
dec = {}
for s in S:
    dec[int(s['move'])] = s['move_decision']
cancel = sorted(m for m, d in dec.items() if d in CANCEL)
fix_lines = [dict(line=int(s['line']), move=int(s['move']), account=pl[s['pgre_line']]['account'])
             for s in S if s['status'] == 'ACCOUNT_DIFF' and s['move_decision'].startswith('FIX_ACCOUNT')]
fix_dates = {}
for s in S:
    if s['move_decision'] in ('FIX_DATE', 'FIX_ACCOUNT+DATE') and s['pgre_line']:
        fix_dates[int(s['move'])] = pl[s['pgre_line']]['date']
owner = {'Park Beach Residence I': 65, 'Park Beach Residence II': 66, 'Park Golf Views': 67, 'Park Residency': 1}
move_to_owner = sorted({int(s['move']) for s in S if s['move_decision'] == 'MOVE_TO_OWNER'})
copy_ids = sorted({int(p['pgre_move']) for p in P if p['move_decision'] == 'COPY_FROM_PGRE'})
# PARTIAL PGRE entries: copy the uncovered lines when they balance on their own (never an instalment invoice)
part = collections.defaultdict(list)
for p in P:
    if p['move_decision'] == 'PARTIAL' and p['status'] == 'MISSING':
        part[int(p['pgre_move'])].append(p)
only_lines = {m: {int(x['pgre_line']) for x in ls} for m, ls in part.items()
              if abs(sum(float(x['balance']) for x in ls)) < 0.005 and any(abs(float(x['balance'])) > 0.005 for x in ls)}
copy_ids = sorted(set(copy_ids) | set(only_lines))
# an Odoo entry cancelled as an extra copy that an instalment points to: relink the instalment to the kept twin
kept_ar = {}
for s in S:
    if s['move_decision'] in ('KEEP', 'FIX_ACCOUNT', 'FIX_DATE', 'FIX_ACCOUNT+DATE') and s['account'] == 'Accounts Receivable':
        kept_ar.setdefault((s['company'], s['balance'], s['date']), int(s['move']))
relink = {int(s['move']): kept_ar.get((s['company'], s['balance'], s['date'])) for s in S
          if s['move_decision'] == 'CANCEL_DUP' and s['account'] == 'Accounts Receivable' and float(s['balance']) > 0}

ctx = {'allowed_company_ids': [1, 2, 3, 4, 5, 6, 7]}
PG2SGC = {1: 64, 2: 58, 3: 65, 4: 66, 5: 67, 6: 1, 7: 68}
moves = {}
for i in range(0, len(copy_ids), 200):
    for m in ro.call('account.move', 'search_read', [('id', 'in', copy_ids[i:i + 200])],
                     fields=['name', 'ref', 'date', 'company_id', 'journal_id', 'move_type', 'state', 'partner_id'], context=ctx):
        moves[m['id']] = dict(name=m['name'], ref=m['ref'] or '', date=m['date'], co=PG2SGC[m['company_id'][0]],
                              journal=m['journal_id'][1], move_type=m['move_type'], state=m['state'], lines=[])
pacc = json.load(open(f'{W}/pgre_lines.json'))['acc']
for i in range(0, len(copy_ids), 200):
    for l in ro.call('account.move.line', 'search_read', [('move_id', 'in', copy_ids[i:i + 200])],
                     fields=['move_id', 'account_id', 'company_id', 'partner_id', 'name', 'debit', 'credit', 'display_type'], context=ctx):
        if l['display_type'] in ('line_section', 'line_note') or not l['account_id']:
            continue
        if l['move_id'][0] in only_lines and l['id'] not in only_lines[l['move_id'][0]]:
            continue
        moves[l['move_id'][0]]['lines'].append(dict(
            account=pacc[f"{l['company_id'][0]}:{l['account_id'][0]}"][0], partner_pgre=l['partner_id'] and l['partner_id'][0],
            partner=l['partner_id'] and l['partner_id'][1], name=l['name'] or '', debit=l['debit'], credit=l['credit']))
import re
norm = lambda x: re.sub(r'[^a-z0-9]', '', (x or '').lower())
chart = {}
for key, (name, code, typ) in pacc.items():
    chart.setdefault(f'{PG2SGC[int(key.split(":")[0])]}|{norm(name)}', [name, code, typ])
need = {f"{m['co']}|{norm(l['account'])}" for m in moves.values() for l in m['lines']}
need |= {f"{s['company']}|{norm(pl[s['pgre_line']]['account'])}" for s in S if s['status'] == 'ACCOUNT_DIFF'}
pgre_chart = {k: chart[k] for k in need if k in chart}
spec = dict(cancel=cancel, fix_lines=fix_lines, fix_dates=fix_dates, move_to_owner=move_to_owner,
            owner_by_project=owner, copy=moves, pgre_chart=pgre_chart, relink=relink)
json.dump(spec, open(f'{W}/r4_spec.json', 'w'))
print('relink', relink, '| partial copies', len(only_lines))
print('cancel', len(cancel), '| fix lines', len(fix_lines), '| fix dates', len(fix_dates), '| move to owner', len(move_to_owner),
      '| copy', len(moves), collections.Counter(m['state'] for m in moves.values()), collections.Counter(m['move_type'] for m in moves.values()))
