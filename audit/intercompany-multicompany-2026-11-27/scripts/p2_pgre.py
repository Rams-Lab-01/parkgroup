"""P2 register: is each wrong-company SGC invoice also recorded in PGRE, and where? Read-only on PGRE (ro.call).

Input evidence/p2_sgc_input.csv (scripts/p2_sgc.sql). Output evidence/p2_register.csv + a summary on stdout.
Matching unit = customer + amount (instalments of a 1%/month plan repeat the same amount, so a group compares counts):
  P  = PGRE invoices in the OWNER company for that customer/amount
  S  = SGC invoices already in the owner company for that customer/amount
  W  = SGC wrong-company invoices in the group
  if S >= P every W is surplus  -> DUPLICATE (PGRE has no such invoice): credit note in the wrong company
  else min(P-S, W) are MISSING_IN_OWNER (PGRE has it in the owner, SGC does not): credit note + reissue in owner
"""
import csv, collections, sys
sys.path.insert(0, r'C:\Parkgroup Data\audit\pgre-funds-gsheet-2026-11-24\scripts')
import ro

EV = r'C:\Parkgroup Data\audit\intercompany-multicompany-2026-11-27\evidence'
SGC2PGRE = {64: 1, 58: 2, 65: 3, 66: 4, 67: 5, 1: 6, 68: 7}
rows = list(csv.DictReader(open(EV + r'\p2_sgc_input.csv', encoding='utf-8')))
ctx = {'allowed_company_ids': list(SGC2PGRE.values())}

# SGC partner -> PGRE partner ids (binding, else exact name)
pmap = {r['partner_id']: [int(x) for x in r['partner_pgre_id'].split(';') if x] for r in rows}
names = sorted({r['partner'] for r in rows if not pmap[r['partner_id']]})
by_name = collections.defaultdict(list)
for p in ro.call('res.partner', 'search_read', [('name', 'in', names)], fields=['name'], context=ctx):
    by_name[p['name']].append(p['id'])
for r in rows:
    if not pmap[r['partner_id']]:
        pmap[r['partner_id']] = by_name.get(r['partner'], [])
all_pids = sorted({i for v in pmap.values() for i in v})

inv = ro.call('account.move', 'search_read',
              [('move_type', '=', 'out_invoice'), ('state', '=', 'posted'), ('partner_id', 'in', all_pids)],
              fields=['name', 'company_id', 'partner_id', 'amount_total', 'invoice_date', 'payment_state', 'property_id'],
              context=ctx)
pg = collections.defaultdict(list)   # (pgre partner, pgre company, amount) -> invoices
for m in inv:
    pg[(m['partner_id'][0], m['company_id'][0], round(m['amount_total']))].append(m)

def pgre_list(r, company):
    out = []
    for pid in pmap[r['partner_id']]:
        for a in (round(float(r['amount_total'])) + d for d in (-1, 0, 1)):
            out += pg.get((pid, SGC2PGRE[company], a), [])
    return {m['name']: m for m in out}.values()

groups = collections.defaultdict(list)
for r in rows:
    groups[(r['partner_id'], r['owner_co'], round(float(r['amount_total'])))].append(r)

out = []
for key, ws in groups.items():
    r0 = ws[0]
    owner_pg = list(pgre_list(r0, int(r0['owner_co'])))
    wrong_pg = list(pgre_list(r0, int(r0['company_id'])))
    s_owner = len({t for w in ws for t in w['owner_twins'].split(';') if t})
    missing = max(0, len(owner_pg) - s_owner)
    for i, w in enumerate(sorted(ws, key=lambda x: x['invoice_date'])):
        if w['move_pgre_id']:
            verdict = 'FROM_PGRE'
        elif not pmap[w['partner_id']]:
            verdict = 'NO_PGRE_CUSTOMER'
        elif i < missing:
            verdict = 'MISSING_IN_OWNER'
        else:
            verdict = 'DUPLICATE'
        out.append(dict(w, pgre_owner_count=len(owner_pg), sgc_owner_count=s_owner,
                        pgre_wrong_company_count=len(wrong_pg),
                        pgre_owner_invoices=';'.join(f"{m['name']}|{m['invoice_date']}|{m['payment_state']}" for m in owner_pg),
                        pgre_wrong_company_invoices=';'.join(f"{m['name']}|{m['company_id'][1]}" for m in wrong_pg),
                        verdict=verdict))

# the 3 PGRE-bound invoices: where PGRE books them and the unit's company there
bound = [int(x) for r in rows for x in r['move_pgre_id'].split(';') if x]
src = {m['id']: m for m in ro.call('account.move', 'read', bound, ['name', 'company_id', 'property_id', 'partner_id',
                                                                    'amount_total'], context=ctx)} if bound else {}
props = {p['id']: p['company_id'] for p in ro.call('product.template', 'read',
         list({m['property_id'][0] for m in src.values() if m['property_id']}), ['company_id', 'name'], context=ctx)} if src else {}
for o in out:
    if o['move_pgre_id']:
        m = src.get(int(o['move_pgre_id'].split(';')[0]))
        o['pgre_source'] = m and f"{m['name']}|{m['company_id'][1]}|unit {m['property_id'] and m['property_id'][1]}|unit co {props.get(m['property_id'] and m['property_id'][0])}"

agency = ro.call('account.move', 'search_count', ['|', ('ref', 'ilike', 'agency receipt'), ('ref', 'ilike', 'IC/2026/')], context=ctx)

cols = list(out[0].keys()) + (['pgre_source'] if 'pgre_source' not in out[0] else [])
with open(EV + r'\p2_register.csv', 'w', newline='', encoding='utf-8') as f:
    w = csv.DictWriter(f, fieldnames=cols, extrasaction='ignore'); w.writeheader(); w.writerows(out)
s = collections.defaultdict(lambda: [0, 0.0, 0.0])
for o in out:
    k = (o['verdict'], o['company_id'], o['owner_co'])
    s[k][0] += 1; s[k][1] += float(o['amount_total']); s[k][2] += float(o['amount_residual'])
for k, v in sorted(s.items()):
    print('SUM', k, v[0], round(v[1], 2), round(v[2], 2))
print('PGRE invoices in the SAME wrong company for these customer/amounts:', sum(1 for o in out if o['pgre_wrong_company_count']))
print('PGRE agency-receipt entries:', agency)
for o in out:
    if o.get('pgre_source'):
        print('BOUND', o['name'], o['company_id'], '->', o['pgre_source'])
