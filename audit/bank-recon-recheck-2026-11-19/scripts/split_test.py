"""Second test for every CANCEL row: is the PGRE line part of ONE bank line that PGRE split into several receipts/payments?
Group = live posted PGRE lines on the same account, same partner (or same entry name family), dates within 3 days of the row.
Proof = a single bank line (same account, +/-7 days) equal to the group's sum (tolerance AED 1.00), or to the sum of any
2..6 lines of that group that include the row's line. Also flags MUTUAL cancels: register rows that name each other as the original."""
import re, itertools, pandas as pd
E = r'C:\Parkgroup Data\audit\bank-recon-recheck-2026-11-19\evidence'
W = pd.read_pickle(E + r'\cancel_window.pkl'); S = pd.read_pickle(E + r'\funds_stmt.pkl'); P = pd.read_pickle(E + r'\pgre_lines.pkl')
R = pd.read_pickle(E + r'\reg.pkl')
S = S[S.amount.ne(0)]
res = []
for o in W.itertuples():
    r = dict(split_proof='', split_bank_row='', split_entries='')
    if o.verdict in ('ALREADY CANCELLED', 'LINE NOT FOUND'): res.append(r); continue
    d = pd.Timestamp(o.date); me = P[P.id == o.line_id].iloc[0]
    g = P[(P.Account == o.Account) & ((P.date - d).abs().dt.days <= 3) & (P.balance * o.amount > 0)]
    nm = lambda v: re.sub(r'\s+', ' ', str(v)).strip().lower()   # by NAME: one buyer can have two contact records
    g = g[g.partner_id_n.map(nm) == nm(me.partner_id_n)] if pd.notna(me.partner_id) else g[g.move_id == me.move_id]
    others = g[g.id != o.line_id]
    sb = S[(S.Account == o.Account) & ((S.date - d).abs().dt.days <= 7) & (S.amount * o.amount > 0)]
    hit = None
    cand = others.sort_values('date').head(12)
    for k in range(1, min(6, len(cand)) + 1):
        for combo in itertools.combinations(cand.itertuples(), k):
            tot = round(o.amount + sum(c.balance for c in combo), 2)
            m = sb[(sb.amount - tot).abs() <= 0.20]
            if len(m):
                hit = (m.iloc[0], combo, tot); break
        if hit: break
    if hit:
        b, combo, tot = hit
        r['split_proof'] = 'SPLIT OF ONE BANK LINE'
        r['split_bank_row'] = f"{b.sheet} row {b.row} {b.date:%d-%b-%Y} {b.amount:,.2f} {str(b.party or '')[:30]}"
        r['split_entries'] = ' + '.join([f"{o.move} {o.amount:,.2f}"] + [f"{c.move} {c.balance:,.2f}" for c in combo]) + f" = {tot:,.2f}"
    res.append(r)
W = pd.concat([W.reset_index(drop=True), pd.DataFrame(res)], axis=1)
# mutual cancels: the 'original' named in the reason is itself cancelled by another row
canc_moves = set(W.move.dropna())
def orig(reason):
    m = re.search(r'(\S+) is the original', str(reason)); return m.group(1) if m else None
reason = R.set_index('ID')['Reason for change']
W['register_original'] = W.ID.map(lambda i: orig(reason.get(i)))
W['original_also_cancelled'] = W.register_original.isin(canc_moves)
W.to_pickle(E + r'\cancel_full.pkl')
print('split proven:'); print(W[W.split_proof != ''].groupby(['Rule', 'kind']).agg(rows=('ID', 'nunique'), amount=('amount', 'sum')).round(2).to_string())
print('\nmutual cancels (original also on a CANCEL row):'); print(W[W.original_also_cancelled].groupby(['Rule', 'kind']).agg(rows=('ID', 'nunique'), amount=('amount', 'sum')).round(2).to_string())
