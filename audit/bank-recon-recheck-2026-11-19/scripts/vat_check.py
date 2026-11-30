"""VAT on bank charges per bank account and month, from the VAT start date (owner 19-Nov: not VAT registered in 2024).
Bank (PGD-Funds): GL Group 'Bank Charges' lines (reversals net in; non-charge lines such as opening balance / cash withdrawal left out).
  VAT on statement = lines described VAT / VALUE ADDED / TAX AMOUNT, plus 5/105 of lines described 'INCL. VAT'.
PGRE (live, read-only): posted entries on that bank GL in that month that debit a bank-charges expense account;
  VAT booked = their lines on a 'VAT Input' account (in entries that also carry other expenses, capped at 5% of the charges).
Output evidence/vat_month.pkl, evidence/vat_entries.pkl."""
import sys, xmlrpc.client, pandas as pd, numpy as np
sys.path.insert(0, r'C:\Parkgroup Data\audit\bank-recon-correction-register-2026-11-18\scripts')
from pgre_draft import creds
E = r'C:\Parkgroup Data\audit\bank-recon-recheck-2026-11-19\evidence'
VAT_START = pd.Timestamp('2025-01-01')          # per owner: 2024 not VAT registered; change per company if a company registered later
url, db, login, key = creds()
uid = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/common').authenticate(db, login, key, {})
X = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/object', allow_none=True)
def call(model, method, *a, **kw):
    assert method in {'search_read', 'read'}; return X.execute_kw(db, uid, key, model, method, list(a), kw)
M = pd.read_pickle(E + r'\match.pkl'); B, P = M['bank'], M['pgre']
B = B[B.gl.astype(str).str.lower().str.contains('bank charge') & (B.date >= VAT_START) & ~B.Account.str.contains('Cash')].copy()
d = B.desc.astype(str)
B = B[~((B.amount.abs() >= 5000) & ~d.str.contains('CHARGE|FEE', case=False))]                 # opening balance, cash withdrawal ...
d = B.desc.astype(str)
B['vat'] = np.where(d.str.contains(r'\bVAT\b|VALUE ADDED|TAX AMOUNT', case=False) & ~d.str.contains('INCL', case=False), -B.amount, 0.0)
B['vat'] += np.where(d.str.contains('INCL', case=False) & d.str.contains('VAT', case=False), -B.amount * 5 / 105, 0.0)
B['charge'] = -B.amount - B.vat
B['month'] = B.date.dt.to_period('M').astype(str)
acc_ids = P.groupby('Account').account_id.first().to_dict()
pm = P[(P.date >= VAT_START)]
mv = sorted(set(pm.move_id))
L = []
for i in range(0, len(mv), 400):
    L += call('account.move.line', 'search_read', [['move_id', 'in', mv[i:i + 400]]], fields=['move_id', 'account_id', 'balance'])
L = pd.DataFrame(L); L['mid'] = L.move_id.map(lambda v: v[0]); L['acc'] = L.account_id.map(lambda v: v[1]); L['aid'] = L.account_id.map(lambda v: v[0])
L['is_chg'] = L.acc.str.contains('bank charge', case=False); L['is_vat'] = L.acc.str.contains('VAT Input', case=False)
bank_aids = set(acc_ids.values())
ent = []
for mid, g in L.groupby('mid'):
    if not g.is_chg.any() or g.acc.str.contains('Merchant', case=False).any(): continue   # card-payment fees belong to the merchant account, not this statement
    chg = g.loc[g.is_chg, 'balance'].sum(); vat = g.loc[g.is_vat, 'balance'].sum()
    other = g[~g.is_chg & ~g.is_vat & ~g.aid.isin(bank_aids) & (g.balance > 0)]
    if len(other): vat = min(vat, round(0.05 * chg, 2) + 0.05)
    pl = pm[pm.move_id == mid].iloc[0]
    ent.append(dict(Account=pl.Account, month=str(pl.date.to_period('M')), move=pl.move, date=pl.date, charges_booked=round(chg, 2), vat_booked=round(vat, 2),
                    mixed=bool(len(other)), vat_accounts=', '.join(sorted(set(g.loc[g.is_vat, 'acc'])))))
EN = pd.DataFrame(ent); EN.to_pickle(E + r'\vat_entries.pkl')
bk = B.groupby(['Account', 'month']).agg(bank_lines=('row', 'size'), bank_charges_excl_vat=('charge', 'sum'), vat_on_statement=('vat', 'sum'),
                                          bank_rows=('row', lambda s: f'rows {s.min()}-{s.max()}'), sheet=('sheet', 'first')).round(2)
pe = EN.groupby(['Account', 'month']).agg(pgre_entries=('move', lambda s: ', '.join(sorted(s))[:250]), charges_booked=('charges_booked', 'sum'),
                                          vat_booked_in_pgre=('vat_booked', 'sum')).round(2)
V = bk.join(pe, how='outer').fillna({'bank_lines': 0, 'bank_charges_excl_vat': 0, 'vat_on_statement': 0, 'charges_booked': 0, 'vat_booked_in_pgre': 0, 'pgre_entries': ''}).reset_index()
V['vat_not_recognised'] = (V.vat_on_statement - V.vat_booked_in_pgre).round(2)
V['entries_in_month'] = V.pgre_entries.map(lambda s: len([x for x in s.split(', ') if x]))
EN['me'] = EN.date.dt.is_month_end
dates = EN.groupby(['Account', 'month']).apply(lambda g: f"{int(g.me.sum())} month-end voucher(s), {int((~g.me).sum())} inside payments / other dates").rename('entry_dates')
V = V.merge(dates.reset_index(), on=['Account', 'month'], how='left')
V.to_pickle(E + r'\vat_month.pkl')
V['k'] = V.Account.str.split(' ').str[0] + ' ' + V.month.str[:4]
print(V.groupby('k')[['bank_charges_excl_vat', 'vat_on_statement', 'charges_booked', 'vat_booked_in_pgre', 'vat_not_recognised']].sum().round(2).to_string())
print('\nmonths:', len(V), '| VAT not recognised (>0.05):', int((V.vat_not_recognised > 0.05).sum()), '| over-booked:', int((V.vat_not_recognised < -0.05).sum()),
      '| months with >1 PGRE charge entry:', int((V.entries_in_month > 1).sum()))
