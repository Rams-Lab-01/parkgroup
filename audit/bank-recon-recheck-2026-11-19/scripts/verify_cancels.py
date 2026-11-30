"""Prove or disprove every CANCEL row of the 18-Nov register against the bank statements (PGD-Funds (4)) and live PGRE.

Test, per account and per exact amount:
  bank lines of that amount (statement, whole history)  vs  posted PGRE lines of that amount on that GL.
  The two lists are paired 1:1 by date (minimum total date gap, scipy assignment). A PGRE line that gets a
  bank line is backed by real money on the statement; a PGRE line left without one is an excess posting.

Verdict per CANCEL row (row = one PGRE line, or several):
  ALREADY CANCELLED        the line is no longer posted in PGRE (someone cancelled it after 18-Nov)
  WRONG - REAL BANK LINE   the line pairs with its own bank line within 45 days -> it is real money, do NOT cancel
  WRONG? - LATE PAIR       pairs with a bank line only across >45 days (bank has enough lines, dates far) -> check
  CANCEL PROVEN            the line is left with no bank line of that amount (more postings than bank lines)
  CANCEL NOT DISPROVEN     no bank line of this amount at all; single-line test cannot see sums -> register evidence stands
"""
import re, numpy as np, pandas as pd
from scipy.optimize import linear_sum_assignment

E = r'C:\Parkgroup Data\audit\bank-recon-recheck-2026-11-19\evidence'
R = pd.read_pickle(E + r'\reg.pkl'); S = pd.read_pickle(E + r'\funds_stmt.pkl'); P = pd.read_pickle(E + r'\pgre_lines.pkl')
C = pd.read_pickle(E + r'\pgre_cancelled.pkl')
S = S[S.amount.ne(0)].copy(); S['amount'] = S.amount.round(2)

pair = {}          # PGRE line id -> (sheet row, statement date, gap days) or None
for (acc, amt), p in P.groupby(['Account', 'balance']):
    s = S[(S.Account == acc) & (S.amount == amt)]
    if s.empty:
        for i in p.id: pair[i] = None
        continue
    pd_ = p.date.values.astype('datetime64[D]').astype(int); sd = s.date.fillna(pd.Timestamp('1900-01-01')).values.astype('datetime64[D]').astype(int)
    cost = np.abs(pd_[:, None] - sd[None, :]).astype(float)
    ri, ci = linear_sum_assignment(cost)
    for i in p.id: pair[i] = None
    for a, b in zip(ri, ci):
        pair[p.id.iloc[a]] = (int(s.row.iloc[b]), s.date.iloc[b], int(cost[a, b]))

def bank_list(acc, amt, other=False):
    s = S[(S.amount == amt) & ((S.Account != acc) if other else (S.Account == acc))]
    return '; '.join(f"{r.Account.split(' ')[0] + ' ' if other else ''}row {r.row} {r.date:%d-%b-%Y}" if pd.notna(r.date) else f"row {r.row} no date" for r in s.head(8).itertuples()) + (' ...' if len(s) > 8 else '')

out = []
for r in R[R.Action == 'CANCEL'].itertuples():
    ids = [int(x) for x in re.findall(r'\d+', str(r[10]))]   # 'PGRE line id(s)'
    acc = r.Account
    for lid in ids:
        lp = P[P.id == lid]
        base = dict(ID=r.ID, Rule=r.Rule, Confidence=r.Confidence, Account=acc, line_id=lid, entry=r[9])
        if lp.empty:
            lc = C[C.id == lid]
            out.append(dict(base, verdict='ALREADY CANCELLED' if not lc.empty else 'LINE NOT FOUND',
                            amount=float(lc.balance.iloc[0]) if not lc.empty else r[12], date=lc.date.iloc[0] if not lc.empty else r[11],
                            proof=(f"cancelled in PGRE by {lc.write_uid_n.iloc[0]} on {lc.write_date.iloc[0]}" if not lc.empty else 'line id not on these GL accounts')))
            continue
        l = lp.iloc[0]; amt = l.balance
        nb = int(((S.Account == acc) & (S.amount == amt)).sum()); np_ = int(((P.Account == acc) & (P.balance == amt)).sum())
        pr = pair.get(lid)
        if pr and np_ > nb:
            v = 'WRONG ENTRY NAMED - cancel its twin'   # an excess exists at this amount, but this line is the one on the bank date
        elif pr and pr[2] <= 45:
            v = 'WRONG - REAL BANK LINE'
        elif pr:
            v = 'WRONG? - LATE PAIR'
        elif nb:
            v = 'CANCEL PROVEN'
        else:
            v = 'CANCEL NOT DISPROVEN'
        twins = P[(P.Account == acc) & (P.balance == amt)].sort_values('date')
        out.append(dict(base, verdict=v, amount=amt, date=l.date, move=l.move, partner=l.partner_id_n, label=l['name'],
                        bank_lines_same_amount=nb, pgre_postings_same_amount=np_,
                        paired_bank_row=(f"row {pr[0]} {pr[1]:%d-%b-%Y} ({pr[2]} days)" if pr and pd.notna(pr[1]) else (f"row {pr[0]}" if pr else '')),
                        bank_rows=bank_list(acc, amt), same_amount_other_accounts=bank_list(acc, amt, True),
                        pgre_postings='; '.join(f"{t.move} {t.date:%d-%b-%Y}" for t in twins.head(8).itertuples()),
                        proof=''))
O = pd.DataFrame(out)
O['kind'] = np.where(O.amount > 0, 'receipt', 'payment')
O.to_pickle(E + r'\cancel_verdicts.pkl')
print(O.groupby(['verdict', 'kind']).agg(lines=('line_id', 'size'), rows=('ID', 'nunique'), amount=('amount', 'sum')).round(2).to_string())
print(); print(O.groupby(['Rule', 'verdict']).size().unstack(fill_value=0).to_string())
