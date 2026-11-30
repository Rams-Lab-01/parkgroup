"""For every CANCEL row: bank lines vs live posted PGRE lines of the same exact amount, same account, within +/-7 and +/-31 days.
If the bank shows at least as many lines as PGRE has postings, the 'duplicate'/'no bank movement' claim is DISPROVEN.
Also lists the same amount in the other 13 accounts within +/-7 days (money that landed elsewhere)."""
import pandas as pd, numpy as np
E = r'C:\Parkgroup Data\audit\bank-recon-recheck-2026-11-19\evidence'
O = pd.read_pickle(E + r'\cancel_verdicts.pkl'); S = pd.read_pickle(E + r'\funds_stmt.pkl'); P = pd.read_pickle(E + r'\pgre_lines.pkl')
S = S[S.amount.ne(0)]
rows = []
for o in O.itertuples():
    if o.verdict in ('ALREADY CANCELLED', 'LINE NOT FOUND'):
        rows.append({}); continue
    d = pd.Timestamp(o.date); r = {}
    for w in (7, 31):
        sb = S[(S.Account == o.Account) & (S.amount == o.amount) & ((S.date - d).abs().dt.days <= w)]
        pb = P[(P.Account == o.Account) & (P.balance == o.amount) & ((P.date - d).abs().dt.days <= w)]
        r[f'bank_{w}d'] = len(sb); r[f'pgre_{w}d'] = len(pb)
        r[f'bank_rows_{w}d'] = '; '.join(f"row {x.row} {x.date:%d-%b-%Y} {str(x.party or x.desc)[:30]}" for x in sb.itertuples())
        r[f'pgre_{w}d_entries'] = '; '.join(f"{x.move} {x.date:%d-%b-%Y} {str(x.partner_id_n or '')[:25]}" for x in pb.itertuples())
    so = S[(S.Account != o.Account) & (S.amount.abs() == abs(o.amount)) & ((S.date - d).abs().dt.days <= 7)]
    r['other_accounts_7d'] = '; '.join(f"{x.Account.split(' ')[0]} row {x.row} {x.date:%d-%b-%Y} {x.amount:,.2f}" for x in so.itertuples())
    rows.append(r)
W = pd.concat([O.reset_index(drop=True), pd.DataFrame(rows)], axis=1)
def test(x):
    if x.verdict in ('ALREADY CANCELLED', 'LINE NOT FOUND'): return x.verdict
    if x.bank_7d >= x.pgre_7d and x.bank_7d > 0: return 'DISPROVEN - bank shows it (+/-7d)'
    if x.bank_31d >= x.pgre_31d and x.bank_31d > 0: return 'DISPROVEN - bank shows it (+/-31d, date differs)'
    if x.bank_7d > 0 or x.bank_31d > 0: return 'CONFIRMED - more PGRE postings than bank lines'
    return 'CONFIRMED - no bank line of this amount near the date'
W['window_test'] = W.apply(test, axis=1)
W.to_pickle(E + r'\cancel_window.pkl')
print(W.groupby(['Rule', 'kind', 'window_test']).agg(rows=('ID', 'nunique'), amount=('amount', 'sum')).round(2).to_string())
