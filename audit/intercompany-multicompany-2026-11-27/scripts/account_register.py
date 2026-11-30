"""Account register: every Odoo 19 account per company vs the PGRE chart of the same company, paired by NAME
(owner rule: never by binding/code). Read-only on both. Output evidence/account_register_20261127.csv + summary.

Flags per Odoo 19 (company, account):
  DUP_NAME        several Odoo accounts in this company share the normalised name (twins from migration/sync)
  NO_CODE         the account has no code for this company (nor its root company: branches share the root's codes)
  NOT_IN_PGRE     no PGRE account of that name in the mapped PGRE company
  TYPE_DIFF       account_type differs from PGRE's
  CODE_DIFF       code differs from PGRE's code
  SHARED          the same Odoo account carries posted lines in more than one company
Balances (posted, all dates and at 31-Oct) are compared per company+name group, twins summed.
"""
import collections, csv, re, subprocess, sys
sys.path.insert(0, r'C:\Parkgroup Data\audit\pgre-funds-gsheet-2026-11-24\scripts')
import ro

EV = r'C:\Parkgroup Data\audit\intercompany-multicompany-2026-11-27\evidence'
CUT = '2026-10-31'
PG2SGC = {1: 64, 2: 58, 3: 65, 4: 66, 5: 67, 6: 1, 7: 68}
SGC2PG = {v: k for k, v in PG2SGC.items()}
norm = lambda s: re.sub(r'[^a-z0-9]', '', (s or '').lower())
ctx = {'allowed_company_ids': list(PG2SGC)}

# PGRE chart per company (code is company-dependent: read it once per company)
pg_acc = {}
for pc in PG2SGC:
    for a in ro.call('account.account', 'search_read', [('company_ids', 'in', [pc])],
                     fields=['name', 'code', 'account_type'], context={'allowed_company_ids': [pc]}):
        pg_acc[(pc, a['id'])] = a
pg_by_name = collections.defaultdict(list)
for (pc, aid), a in pg_acc.items():
    pg_by_name[(pc, norm(a['name']))].append(a)

def pg_bal(extra):
    g = ro.call('account.move.line', 'read_group', [('parent_state', '=', 'posted')] + extra, ['balance:sum'],
                ['company_id', 'account_id'], lazy=False, context=ctx)
    return {(r['company_id'][0], r['account_id'][0]): r['balance'] for r in g if r['company_id'] and r['account_id']}
pgl, pgc = pg_bal([]), pg_bal([('date', '<=', CUT)])
pg_name_bal = collections.defaultdict(lambda: [0.0, 0.0])
for (pc, aid), b in pgl.items():
    if (pc, aid) in pg_acc:
        pg_name_bal[(pc, norm(pg_acc[(pc, aid)]['name']))][0] += b
for (pc, aid), b in pgc.items():
    if (pc, aid) in pg_acc:
        pg_name_bal[(pc, norm(pg_acc[(pc, aid)]['name']))][1] += b

sql = f"""with used as (
  select l.company_id co, l.account_id aid, count(*) n, sum(l.balance) live,
         coalesce(sum(l.balance) filter (where l.date<='{CUT}'),0) cut, max(l.date) last
  from account_move_line l join account_move m on m.id=l.move_id and m.state='posted' group by 1,2),
chart as (select r.res_company_id co, r.account_account_id aid from account_account_res_company_rel r),
k as (select co, aid from used union select co, aid from chart)
select k.co, a.id, a.name->>'en_US', a.account_type, coalesce(a.code_store->>(k.co::text), a.code_store->>(split_part(c.parent_path,'/',1))), a.active,
  coalesce(u.n,0), round(coalesce(u.live,0),2), round(coalesce(u.cut,0),2), u.last,
  (select count(distinct u2.co) from used u2 where u2.aid=a.id)
from k join account_account a on a.id=k.aid join res_company c on c.id=k.co left join used u on u.co=k.co and u.aid=k.aid
where k.co in (1,58,64,65,66,67,68)"""
cmd = ['ssh', 'vps-root', 'DBC=sgc_rent_mt_db; U=$(docker exec $DBC printenv POSTGRES_USER); '
       'docker exec -i $DBC psql -U $U -d sgc_mt_parkgroup -AtF"\t"']
rows = [l.split('\t') for l in subprocess.run(cmd, input=sql, capture_output=True, text=True, check=True,
                                              encoding='utf-8').stdout.strip().splitlines()]
grp = collections.defaultdict(list)
for r in rows:
    grp[(int(r[0]), norm(r[2]))].append(r)

out = []
for (co, nm), rs in grp.items():
    pc = SGC2PG[co]
    pgs = pg_by_name.get((pc, nm), [])
    pga = pgs[0] if pgs else None
    s_live = sum(float(r[7]) for r in rs); s_cut = sum(float(r[8]) for r in rs)
    p_live, p_cut = pg_name_bal.get((pc, nm), [0.0, 0.0])
    for r in rs:
        flags = []
        if len(rs) > 1: flags.append('DUP_NAME')
        if not r[4]: flags.append('NO_CODE')
        if not pga: flags.append('NOT_IN_PGRE')
        else:
            if pga['account_type'] != r[3]: flags.append('TYPE_DIFF')
            if r[4] and pga['code'] and pga['code'] != r[4]: flags.append('CODE_DIFF')
        if int(r[10]) > 1: flags.append('SHARED')
        out.append(dict(company=co, account_id=r[1], name=r[2], type=r[3], code=r[4], active=r[5], lines=r[6],
                        balance_live=r[7], balance_31oct=r[8], last_date=r[9], companies_using=r[10],
                        pgre_id=pga and pga['id'], pgre_name=pga and pga['name'], pgre_code=pga and pga['code'],
                        pgre_type=pga and pga['account_type'], pgre_dup=len(pgs),
                        group_sgc_live=round(s_live, 2), group_pgre_live=round(p_live, 2),
                        group_diff_live=round(s_live - p_live, 2), group_sgc_31oct=round(s_cut, 2),
                        group_pgre_31oct=round(p_cut, 2), group_diff_31oct=round(s_cut - p_cut, 2),
                        flags=' '.join(flags)))
# PGRE accounts with a balance and no Odoo 19 account of that name in the mapped company
missing = [(pc, a) for (pc, nm), lst in pg_by_name.items() for a in lst
           if (PG2SGC[pc], nm) not in grp and abs(pg_name_bal.get((pc, nm), [0, 0])[0]) > 0.005]
for pc, a in missing:
    out.append(dict(company=PG2SGC[pc], name='', pgre_id=a['id'], pgre_name=a['name'], pgre_code=a['code'],
                    pgre_type=a['account_type'], group_pgre_live=round(pg_name_bal[(pc, norm(a['name']))][0], 2),
                    flags='MISSING_IN_SGC'))
cols = list(out[0])
with open(EV + r'\account_register_20261127.csv', 'w', newline='', encoding='utf-8') as fh:
    w = csv.DictWriter(fh, fieldnames=cols); w.writeheader(); w.writerows(out)

c = collections.Counter(f for o in out for f in (o['flags'] or 'OK').split())
print('RES accounts (company x account):', sum(1 for o in out if o.get('account_id')), 'PGRE-only with balance:', len(missing))
print('RES flag counts', dict(c))
used = [o for o in out if o.get('account_id') and o['lines'] != '0']
print('RES with posted lines:', len(used), '| flagged among them:', sum(1 for o in used if o['flags']))
groups = {(o['company'], norm(o['name'])): o for o in used}
off = [g for g in groups.values() if abs(g['group_diff_31oct']) > 0.005]
print('RES name groups with lines:', len(groups), '| balance differs from PGRE at 31 Oct:', len(off),
      '| abs diff sum', round(sum(abs(g['group_diff_31oct']) for g in off), 2))
