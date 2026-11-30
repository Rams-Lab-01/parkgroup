"""Rebuild the reconciliation input from LIVE posted PGRE lines (read-only) + the bank statements.

Statement lines keep the 17-Nov match only when every Odoo entry they were matched to is still posted;
otherwise they reopen and the engine re-matches them. Cancelled entries leave the GL entirely.
"""
import pickle, re, pandas as pd
from pgre_ro import PGRE

c = PGRE()
d = pickle.load(open('rep.pkl', 'rb'))
best = pickle.load(open('live_match.pkl', 'rb'))['best']
ok = best[best.amt_ok].copy(); ok['id'] = ok.id.astype(int)

# strict group -> bank/cash account ids (dominant account per group; Cash = the four PGI cash accounts)
cnt = ok.groupby(['Account', 'account_id', 'account_id_n', 'company_id_n']).size().reset_index(name='n')
G = {}
for acc, g in cnt.groupby('Account'):
    g = g.sort_values('n', ascending=False)
    if acc.startswith('Cash Account'):
        g = g[g.company_id_n.eq('PARK GROUP INVESTMENT LLC') & g.account_id_n.isin(['Cash', 'Cash in Hand', 'Cash- AJ', 'OLD Cash AJ'])]
    else:
        g = g.head(1)
    for r in g.itertuples(): G[int(r.account_id)] = (acc, r.account_id_n, r.company_id_n)
# PGI cash accounts with no snapshot line still belong in scope
for a in c.call('account.account', 'search_read', [['name', 'in', ['Cash', 'Cash in Hand', 'Cash- AJ', 'OLD Cash AJ']]],
                fields=['id', 'name', 'company_ids'], context={'active_test': False}):
    if 2 in (a.get('company_ids') or []) and a['id'] not in G:
        G[a['id']] = ('Cash Account - group cash book', a['name'], 'PARK GROUP INVESTMENT LLC')
print('accounts in scope:'); [print(' ', k, v) for k, v in sorted(G.items(), key=lambda x: x[1][0])]

lines = c.call('account.move.line', 'search_read', [['account_id', 'in', list(G)], ['parent_state', 'in', ['posted', 'draft']]],
               fields=['id', 'move_id', 'date', 'balance', 'parent_state', 'account_id', 'partner_id', 'journal_id', 'company_id', 'name'])
L = pd.DataFrame(lines)
for col in ['move_id', 'account_id', 'partner_id', 'journal_id', 'company_id']:
    L[col + '_n'] = L[col].map(lambda v: v[1] if v else None); L[col] = L[col].map(lambda v: v[0] if v else None)
L['date'] = pd.to_datetime(L.date); L['balance'] = L.balance.round(2)
L['Account'] = L.account_id.map(lambda a: G[a][0])
mv_ids = sorted(set(L.move_id))
mv = []
for i in range(0, len(mv_ids), 500):
    mv += c.call('account.move', 'search_read', [['id', 'in', mv_ids[i:i + 500]]], fields=['id', 'name', 'ref', 'state'])
mvn = {m['id']: m['name'] for m in mv}; mvref = {m['id']: (m['ref'] or '') for m in mv}
L['move'] = L.move_id.map(mvn)
drafts = L[L.parent_state == 'draft']; P = L[L.parent_state == 'posted'].copy()

# contra lines for every move touching the bank accounts
allm = []
for i in range(0, len(mv_ids), 400):
    allm += c.call('account.move.line', 'search_read', [['move_id', 'in', mv_ids[i:i + 400]]],
                   fields=['move_id', 'account_id', 'balance', 'partner_id'])
contra = {}
for x in allm:
    contra.setdefault(x['move_id'][0], []).append(
        f"{'Dr' if x['balance'] > 0 else 'Cr'} {x['account_id'][1]} {abs(x['balance']):,.2f}" + (f" [{x['partner_id'][1]}]" if x['partner_id'] else ''))

# ---- fresh base match on live data: exact amount 1:1, nearest date (<=7d, then <=45d), per account
S = d['stmt'].copy()
S['Date'] = pd.to_datetime(S['Date'], errors='coerce'); S['amt'] = S['Amount (AED)'].astype(float).round(2)
P = P.reset_index(drop=True)
o_start = P.groupby('Account').date.min()
S['Match status'] = 'NOT IN ODOO'; S['Matched Odoo entry'] = ''; S['Note'] = ''
S.loc[S.Date < S.Account.map(o_start), 'Match status'] = 'PRE-ODOO (LEGACY)'
S.loc[S.Date.isna(), 'Match status'] = 'NO DATE'
P['Match status'] = ''
pairs = []
for acc in S.Account.unique():
    s = S[(S.Account == acc) & S['Match status'].eq('NOT IN ODOO')]; o = P[P.Account == acc]
    for lim in (7, 45):
        so = s[S.loc[s.index, 'Match status'].eq('NOT IN ODOO')]; oo = o[P.loc[o.index, 'Match status'].eq('')]
        cand = so.reset_index().merge(oo.reset_index(), left_on='amt', right_on='balance', suffixes=('_s', '_o'))
        cand['dd'] = (cand.Date - cand.date).abs().dt.days
        cand = cand[cand.dd <= lim].sort_values(['dd', 'index_s'])
        us, uo = set(), set()
        for r in cand.itertuples():
            if r.index_s in us or r.index_o in uo: continue
            us.add(r.index_s); uo.add(r.index_o); pairs.append((r.index_s, r.index_o, r.dd))
            S.loc[r.index_s, 'Match status'] = 'MATCHED' if r.dd <= 3 else 'DATE DIFFERENCE'
            S.loc[r.index_s, 'Matched Odoo entry'] = P.loc[r.index_o, 'move']
            P.loc[r.index_o, 'Match status'] = 'MATCHED'
# classify the open Odoo lines the way the engine expects
op = P['Match status'].eq('')
dup = P[op].groupby(['Account', 'balance']).date.transform(lambda x: x.diff().abs().dt.days.fillna(99).le(3) | x.diff(-1).abs().dt.days.fillna(99).le(3))
P.loc[op, 'Match status'] = 'ODOO ONLY (NO STATEMENT)'
P.loc[op & P.move.str.startswith('MISC'), 'Match status'] = 'MANUAL VOUCHER (NO STATEMENT)'
P.loc[op & P.move.str.match(r'^(BR|BP|CR|CP|ChqP|ChqR)/'), 'Match status'] = 'ODOO PAYMENT ONLY'
P.loc[dup[dup].index, 'Match status'] = 'POSSIBLE DUPLICATE (ODOO)'
print('base matched pairs:', len(pairs), '| stmt open:', int(S['Match status'].eq('NOT IN ODOO').sum()), '| odoo open:', int((P['Match status'] != 'MATCHED').sum()))
S = S.drop(columns=['amt'])
odoo = pd.DataFrame({'Account': P.Account, 'Date': P.date, 'Journal': P.journal_id_n,
                     'Entry no.': P.move + ' (' + [ (mvref.get(m) or (n if isinstance(n, str) else ''))[:60] for m, n in zip(P.move_id, P.name)] + ')', 'Partner': P.partner_id_n,
                     'Debit (AED)': P.balance.clip(lower=0), 'Credit (AED)': (-P.balance).clip(lower=0), 'Balance (AED)': P.balance,
                     'Match status': P['Match status'], 'line_id': P.id, 'move_id': P.move_id, 'company': P.company_id_n,
                     'journal': P.journal_id_n, 'bank_account': P.account_id_n}).reset_index(drop=True)
out = dict(d); out['stmt'] = S; out['odoo'] = odoo
pickle.dump(out, open('rep_live.pkl', 'wb'))
cnum = {}
for x in allm:
    cnum.setdefault(x['move_id'][0], []).append((x['account_id'][0], x['account_id'][1], round(x['balance'], 2)))
pickle.dump(dict(G=G, contra=contra, cnum=cnum, drafts=drafts, mvn=mvn, pairs=pairs), open('live_meta.pkl', 'wb'))
bank = S.groupby('Account')['Amount (AED)'].sum(); gl = odoo.groupby('Account')['Balance (AED)'].sum()
print(pd.DataFrame({'bank': bank, 'live_gl': gl, 'diff': (gl - bank).round(2)}).round(2).to_string())
