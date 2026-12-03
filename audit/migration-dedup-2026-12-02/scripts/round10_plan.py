"""Read-only: turn the entry-by-entry verdict workbook into an apply plan for round10_apply.py.
usage: python round10_plan.py <dir with odoo_now3.json, pgre_now3.pkl> <verdict.xlsx> <out plan.json>
Plan keys: delete (odoo ids), draft (odoo ids), repoint ({move, lines: [[odoo acc, amount, pgre acc]]}), redate
({move, date}), rewrite ({move, pgre}), copy ({pgre}), post_draft ({move, pgre}), pgre ({pgre id: entry with lines}).
"""
import json, pickle, re, sys
from collections import Counter
import openpyxl

sys.path.insert(0, r'C:\Parkgroup Data\audit\pgre-funds-gsheet-2026-11-24\scripts')
from ro import call  # noqa: E402  read-only

D, VX, OUT = sys.argv[1:4]
ak = lambda n: re.sub(r'\s+', ' ', (n or '').strip().lower())
O = {o['id']: o for o in json.load(open(D + '/odoo_now3.json', encoding='utf-8'))}
P = pickle.load(open(D + '/pgre_now3.pkl', 'rb'))
acc = {i: ak(a['name']) for i, a in P['acc'].items()}
pl = {}
for l in P['lines']:
    if l['account_id']:
        pl.setdefault(l['move_id'][0], []).append((acc[l['account_id'][0]], round(l['balance'], 2)))
ws = openpyxl.load_workbook(VX, read_only=True).worksheets[1]
R = list(ws.iter_rows(values_only=True)); H = {h: i for i, h in enumerate(R[0])}
rows = [{h: r[i] for h, i in H.items()} for r in R[1:]]
link_pids = set()
plan = dict(rename=[], delete=[], draft=[], repoint=[], redate=[], rewrite=[], copy=[], post_draft=[], pgre={})
OWNER_DELETE = {'INV/2026/00081'}  # owner 2 Dec: delete Odoo's, copy PGRE's
for x in rows:
    v, oid, pid = x['Verdict'], x['Odoo id'], x['PGRE id']
    if v.startswith('NOT VALID yet'):
        plan['draft'].append(oid)
    elif v.startswith('NOT VALID') or (v == 'CHECK - owner' and x['Odoo entry'] in OWNER_DELETE):
        plan['delete'].append(oid)
        if v == 'CHECK - owner':
            plan['copy'].append(pid)
    elif v.startswith('VALID - copy to Odoo'):
        plan['copy'].append(pid); link_pids.add(pid)
    elif v == 'VALID - post the Odoo draft':
        plan['post_draft'].append(dict(move=int(re.search(r'id (\d+)', x['Reason']).group(1)), pgre=pid))
    elif v.startswith('VALID - keep (only Odoo copy'):
        tw = re.search(r'stands for PGRE (\S+?)\.?$', x['Reason']).group(1)
        pid = next(m['id'] for m in P['moves'] if m['name'] == tw and m['state'] == 'posted'
                   and m['company_id'][0] == {1: 6, 58: 2, 64: 1, 65: 3, 66: 4, 67: 5, 68: 7}[O[oid]['co']])
        v = 'VALID entry - move the Odoo line to the PGRE account (keep Odoo date)'
        plan['rename'].append(dict(move=oid, name=tw))
    if v.startswith('VALID entry'):
        o, keep_date = O[oid], 'keep Odoo date' in v
        link_pids.add(pid)
        if 'correct the Odoo lines' in v or 'signs reversed' in v:
            plan['rewrite'].append(dict(move=oid, pgre=pid))
            continue
        oc = Counter((ak(a), round(b, 2)) for a, b, t in o['ls'] or [])
        pc = Counter(pl.get(pid, []))
        oo, pp = list((oc - pc).elements()), list((pc - oc).elements())
        mp = []
        for a, b in oo:
            t = [pa for pa, pb in pp if pb == b]
            if len(set(t)) != 1:
                mp = None; break
            mp.append([a, b, t[0]]); pp.remove((t[0], b))
        if mp is None or pp:
            plan['rewrite'].append(dict(move=oid, pgre=pid))
        elif mp:
            plan['repoint'].append(dict(move=oid, lines=mp))
        pdate = P_date = next(m['date'] for m in P['moves'] if m['id'] == pid)
        if not keep_date and o['date'] != pdate:
            plan['redate'].append(dict(move=oid, date=pdate))
# PGRE detail for rewrites, copies and drafts
need = sorted({r['pgre'] for r in plan['rewrite'] + plan['post_draft']} | set(plan['copy']))
C = {'allowed_company_ids': [1, 2, 3, 4, 5, 6, 7]}
mv = call('account.move', 'read', need, ['name', 'date', 'invoice_date', 'invoice_date_due', 'move_type', 'partner_id',
                                        'journal_id', 'company_id', 'ref', 'line_ids', 'write_date'], context=C)
ln = {l['id']: l for l in call('account.move.line', 'read', [i for m in mv for i in m['line_ids']],
                                ['account_id', 'name', 'balance', 'display_type', 'partner_id'], context=C)}
for m in mv:
    plan['pgre'][m['id']] = dict(
        name=m['name'], date=m['date'], invoice_date=m['invoice_date'] or False, due=m['invoice_date_due'] or False,
        move_type=m['move_type'], partner=(m['partner_id'] or [0, False])[1], journal=m['journal_id'][1],
        company=m['company_id'][0], ref=m['ref'] or False, write_date=m['write_date'],
        lines=[dict(account=P['acc'][ln[i]['account_id'][0]]['name'], balance=round(ln[i]['balance'], 2), label=ln[i]['name'] or '',
                    display_type=ln[i]['display_type'], partner=(ln[i]['partner_id'] or [0, False])[1])
               for i in m['line_ids'] if ln[i]['account_id'] and abs(ln[i]['balance']) >= 0.005])
# PGRE reconciliations of every entry the plan touches: Odoo re-creates them by entry number and account
link_pids |= {r['pgre'] for r in plan['post_draft']}
pl_ = call('account.move.line', 'search_read', [('move_id', 'in', sorted(link_pids)), ('account_id.reconcile', '=', True)],
           ['move_id', 'account_id', 'matched_debit_ids', 'matched_credit_ids'], context=C)
parts = call('account.partial.reconcile', 'read', sorted({p for l in pl_ for p in l['matched_debit_ids'] + l['matched_credit_ids']}),
             ['debit_move_id', 'credit_move_id'], context=C)
cl = {l['id']: l for l in call('account.move.line', 'read', sorted({x for p in parts for x in (p['debit_move_id'][0], p['credit_move_id'][0])}),
                                ['move_id', 'account_id', 'company_id'], context=C)}
plan['links'] = []
for l in pl_:
    ids = {x for p in parts if p['id'] in l['matched_debit_ids'] + l['matched_credit_ids'] for x in (p['debit_move_id'][0], p['credit_move_id'][0])}
    names_ = {cl[i]['move_id'][1].split(' (')[0] for i in ids}
    if ids and not any(re.match(r'R?INV/', n) for n in names_):  # customer invoices follow Odoo's schedule
        plan['links'].append(dict(company=cl[min(ids)]['company_id'][0], account=P['acc'][l['account_id'][0]]['name'],
                                  entries=sorted({cl[i]['move_id'][1].split(' (')[0] for i in ids})))
# PGRE accounts the plan books to (Odoo creates any it lacks, same name, code and type)
names = {t for r in plan['repoint'] for _, _, t in r['lines']} | {ak(l['account']) for e in plan['pgre'].values() for l in e['lines']}
ids = [i for i, n in acc.items() if n in names]
plan['accounts'] = {ak(a['name']): dict(name=a['name'], code=a['code'], type=a['account_type'], reconcile=a['reconcile'])
                    for a in call('account.account', 'read', ids, ['name', 'code', 'account_type', 'reconcile'], context=C)}
json.dump(plan, open(OUT, 'w'), indent=1)
print({k: len(v) for k, v in plan.items()})
