"""Cash/bank/escrow balances: PGRE GL vs Odoo 19 (sgc_mt_parkgroup) vs PGRE FUNDS sheet, per PGRE account.
Read-only on all three. Usage: python funds_compare.py <sheet_reported.json> > out.csv
sheet_reported.json = {pgre_account_id: reported balance (sheet column H)}.
"""
import csv, json, subprocess, sys
sys.path.insert(0, r'C:\Parkgroup Data\audit\pgre-funds-gsheet-2026-11-24\scripts')
import ro

CUT = '2026-10-31'
IDS = [4641, 4642, 4650, 4651, 885, 4639, 6531, 4638, 4259, 4260, 4261, 381, 4273, 4314, 2645, 6510, 6513, 6753, 1221,
       2647, 6515, 1330, 6504, 213, 1324, 5050, 717, 5051, 5052, 6492, 5056, 5092, 6777, 2165, 2375, 2206, 2161, 6485,
       6486, 2241, 1053]
PG2SGC_CO = {1: 64, 2: 58, 3: 65, 4: 66, 5: 67, 6: 1, 7: 68}
sheet = {int(k): v for k, v in json.load(open(sys.argv[1])).items()}
ctx = {'allowed_company_ids': list(PG2SGC_CO)}
acc = {a['id']: a for a in ro.call('account.account', 'read', IDS, ['name', 'company_ids'], context=ctx)}

def pg_bal(extra):
    g = ro.call('account.move.line', 'read_group', [('account_id', 'in', IDS), ('parent_state', '=', 'posted')] + extra,
                ['balance:sum'], ['account_id', 'company_id'], lazy=False, context=ctx)
    return {(r['account_id'][0], r['company_id'][0]): r['balance'] for r in g}

pg_live, pg_cut = pg_bal([]), pg_bal([('date', '<=', CUT)])
pairs = [(a, acc[a]['company_ids'][0]) for a in IDS]
vals = ','.join(f'({a},{PG2SGC_CO[c]})' for a, c in pairs)
sql = f"""with k(pg,co) as (values {vals})
select k.pg, k.co, b.vps_id, a.name->>'en_US',
  coalesce(sum(l.balance) filter (where m.state='posted'),0),
  coalesce(sum(l.balance) filter (where m.state='posted' and l.date<='{CUT}'),0),
  max(l.date) filter (where m.state='posted')
from k left join pgre_sync_binding b on b.model='account.account' and b.pgre_id=k.pg
left join account_account a on a.id=b.vps_id
left join account_move_line l on l.account_id=b.vps_id and l.company_id=k.co
left join account_move m on m.id=l.move_id
group by 1,2,3,4"""
cmd = ['ssh', 'vps-root', 'DBC=sgc_rent_mt_db; U=$(docker exec $DBC printenv POSTGRES_USER); '
       'docker exec -i $DBC psql -U $U -d sgc_mt_parkgroup -AtF"|"']
out = subprocess.run(cmd, input=sql, capture_output=True, text=True, check=True).stdout
sgc = {int(r[0]): r for r in (l.split('|') for l in out.strip().splitlines())}

w = csv.writer(sys.stdout)
w.writerow(['pgre_account', 'name_pgre', 'name_sgc', 'company', 'pgre_cut', 'sgc_cut', 'diff_cut',
            'pgre_live', 'sgc_live', 'diff_live', 'sheet_reported', 'sgc_minus_reported', 'sgc_last_date'])
for a, c in pairs:
    s = sgc.get(a)
    p_cut, p_live = round(pg_cut.get((a, c), 0), 2), round(pg_live.get((a, c), 0), 2)
    s_live, s_cut = (round(float(s[4]), 2), round(float(s[5]), 2)) if s and s[2] else (None, None)
    rep = sheet.get(a)
    w.writerow([a, acc[a]['name'], s[3] if s else '', PG2SGC_CO[c], p_cut, s_cut,
                None if s_cut is None else round(s_cut - p_cut, 2), p_live, s_live,
                None if s_live is None else round(s_live - p_live, 2), rep,
                None if (rep is None or s_live is None) else round(s_live - rep, 2), s[6] if s else ''])
