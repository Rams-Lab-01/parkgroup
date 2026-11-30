"""Line-level bank reconciliation: bank statement (updated PGD-Funds) vs live posted PGRE, per account.

Every bank line and every PGRE line ends in exactly one group. Stages run strongest evidence first and consume what they use:
  E7    same amount, 1:1, nearest date, <= 7 days
  E45   same amount, 1:1, <= 45 days
  NIL-P PGRE line and its exact reversal (same account, opposite amount, <= 45 days) - no bank movement, nets to nil
  NIL-B bank line and its exact reversal (same day +/- 3) - nets to nil
  SPL-P several PGRE lines of one buyer (+/-3 days, 2..5 lines) = one bank line (<= AED 0.20)
  SPL-B one PGRE line = 2..4 bank lines within +/-3 days (<= AED 0.20)  (charge + VAT, split transfers)
  SUM-B one PGRE line = several bank lines of the same month (exact, meet-in-the-middle over <= 22 lines)
  SUM-P one bank line = several PGRE lines of the same month (exact)
  E120  same amount, 1:1, <= 120 days (date differs)
Whatever is left is a reconciling item. Output: evidence/match.pkl {groups, bank, pgre}.
"""
import itertools, sys, re, pandas as pd, numpy as np

E = r'C:\Parkgroup Data\audit\bank-recon-recheck-2026-11-19\evidence'
B = pd.read_pickle(sys.argv[1] if len(sys.argv) > 1 else E + r'\funds_stmt_new.pkl')
P = pd.read_pickle(E + r'\pgre_lines.pkl')
B = B[B.amount.ne(0)].reset_index(drop=True); B['bid'] = B.index; B['amount'] = B.amount.round(2)
P = P.reset_index(drop=True); P['pid'] = P.index
nm = lambda v: re.sub(r'\s+', ' ', str(v)).strip().lower() if v is not None and v == v else ''
P['pn'] = P.partner_id_n.map(nm)
ub, up = set(), set()          # used bank / pgre ids
G = []                         # groups

def add(rule, bids, pids, note=''):
    bids, pids = list(bids), list(pids)
    G.append(dict(rule=rule, bids=bids, pids=pids, acc=(B.Account[bids[0]] if bids else P.Account[pids[0]]),
                  diff=round(P.balance[pids].sum() - B.amount[bids].sum(), 2), note=note))
    ub.update(bids); up.update(pids)

def ob(acc): return B[(B.Account == acc) & ~B.bid.isin(ub)]
def op(acc): return P[(P.Account == acc) & ~P.pid.isin(up)]

def one_to_one(acc, lim, rule):
    b, p = ob(acc), op(acc)
    c = b[['bid', 'amount', 'date']].merge(p[['pid', 'balance', 'date']], left_on='amount', right_on='balance', suffixes=('_b', '_p'))
    c['gap'] = (c.date_b - c.date_p).abs().dt.days
    c = c[c.gap <= lim].sort_values(['gap', 'bid'])
    for r in c.itertuples():
        if r.bid in ub or r.pid in up: continue
        add(rule, [r.bid], [r.pid], f'{r.gap} days apart' if r.gap else '')

def subset(cands, target, tol=0.005, maxn=22, mink=2):
    cands = cands[:maxn]
    if len(cands) < mink: return None
    h = len(cands) // 2; L, R = cands[:h], cands[h:]
    rs = {}
    for k in range(len(R) + 1):
        for c in itertools.combinations(R, k): rs.setdefault(round(sum(a for _, a in c), 2), c)
    for k in range(len(L) + 1):
        for c in itertools.combinations(L, k):
            m = rs.get(round(target - sum(a for _, a in c), 2))
            if m is not None and len(c) + len(m) >= mink: return [i for i, _ in c + m]
    return None

# BULK: lump vouchers cancelled by a "Reversal of Multiple units JVs" voucher (lump set as identified in the 18-Nov register, rule R0b).
# Grouped first so the lumps cannot match single bank lines; the group's net is the gap still on the ledger.
REG = pd.read_pickle(E + r'\reg.pkl'); REG = REG[REG.Rule.astype(str).str.startswith('R0b')]
for acc, g in REG.groupby('Account'):
    ids = [int(i) for v in g['PGRE line id(s)'].dropna().astype(str) for i in re.findall(r'\d+', v)]
    pids = P[P.id.isin(ids) & (P.Account == acc)].pid.tolist()
    if pids: add('BULK', [], pids, f'{len(pids) - 1} lump vouchers + their bulk reversal; net = gap still on the ledger')

for acc in sorted(set(B.Account) | set(P.Account)):
    one_to_one(acc, 7, 'E7'); one_to_one(acc, 45, 'E45')
    # NIL-P: PGRE line and its reversal
    p = op(acc)
    for r in p.sort_values('date').itertuples():
        if r.pid in up: continue
        q = op(acc); q = q[(q.balance == -r.balance) & (q.pid != r.pid) & ((q.date - r.date).abs().dt.days <= 45)]
        if len(q): add('NIL-P', [], [r.pid, q.pid.iloc[0]], 'entry and its reversal net to nil')
    b = ob(acc)
    for r in b.itertuples():
        if r.bid in ub: continue
        q = ob(acc); q = q[(q.amount == -r.amount) & (q.bid != r.bid) & ((q.date - r.date).abs().dt.days <= 3)]
        if len(q): add('NIL-B', [r.bid, q.bid.iloc[0]], [], 'bank line and its reversal')
    # SPL-P: several PGRE lines of one buyer = one bank line
    for r in ob(acc).sort_values('amount', key=abs, ascending=False).itertuples():
        if r.bid in ub: continue
        q = op(acc); q = q[(q.balance * r.amount > 0) & ((q.date - r.date).abs().dt.days <= 7) & q.pn.ne('')]
        for pn, g in q.groupby('pn'):
            g = g.sort_values('date').head(10); hit = None
            for k in range(2, min(5, len(g)) + 1):
                for c in itertools.combinations(g.itertuples(), k):
                    if abs(sum(x.balance for x in c) - r.amount) <= 0.20 and max(x.date for x in c) - min(x.date for x in c) <= pd.Timedelta(days=3):
                        hit = c; break
                if hit: break
            if hit: add('SPL-P', [r.bid], [x.pid for x in hit], f'{len(hit)} PGRE receipts/payments of {pn} = one bank line'); break
    # SPL-B: one PGRE line = 2..4 bank lines within +/-3 days
    for r in op(acc).sort_values('balance', key=abs, ascending=False).itertuples():
        if r.pid in up: continue
        q = ob(acc); q = q[(q.amount * r.balance > 0) & (q.amount.abs() < abs(r.balance)) & ((q.date - r.date).abs().dt.days <= 3)].head(16)
        hit = None
        for k in range(2, min(4, len(q)) + 1):
            for c in itertools.combinations(q.itertuples(), k):
                if abs(sum(x.amount for x in c) - r.balance) <= 0.20: hit = c; break
            if hit: break
        if hit: add('SPL-B', [x.bid for x in hit], [r.pid], f'one PGRE line = {len(hit)} bank lines')
    # SUM-B / SUM-P: monthly summary vouchers (exact)
    for r in op(acc).sort_values('balance', key=abs, ascending=False).itertuples():
        if r.pid in up: continue
        q = ob(acc); q = q[(q.date.dt.to_period('M') == r.date.to_period('M')) & (q.amount * r.balance > 0) & (q.amount.abs() <= abs(r.balance))]
        ids = subset(list(zip(q.bid, q.amount)), r.balance)
        if ids: add('SUM-B', ids, [r.pid], f'one PGRE voucher = {len(ids)} bank lines of {r.date:%b-%Y}')
    for r in ob(acc).sort_values('amount', key=abs, ascending=False).itertuples():
        if r.bid in ub or pd.isna(r.date): continue
        q = op(acc); q = q[(q.date.dt.to_period('M') == r.date.to_period('M')) & (q.balance * r.amount > 0) & (q.balance.abs() <= abs(r.amount))]
        ids = subset(list(zip(q.pid, q.balance)), r.amount)
        if ids: add('SUM-P', [r.bid], ids, f'one bank line = {len(ids)} PGRE lines of {r.date:%b-%Y}')
    one_to_one(acc, 120, 'E120')
    # MONTH: what is still open in a month agrees in total on both sides (summary vouchers over > 22 lines) - per sign, then net
    for sign in (1, -1, 0):
        b, p = ob(acc), op(acc)
        if sign: b, p = b[b.amount * sign > 0], p[p.balance * sign > 0]
        bm, pm = b.groupby(b.date.dt.to_period('M')), dict(list(p.groupby(p.date.dt.to_period('M'))))  # get_group misses Period keys
        for m, gb in bm:
            if m not in pm: continue
            gp = pm[m]
            if abs(gb.amount.sum() - gp.balance.sum()) <= 1.00:
                add('MONTH', gb.bid, gp.pid, f'{m}: {len(gp)} PGRE line(s) = {len(gb)} bank lines in total')
    # MONTH2: two consecutive months agree in total (voucher posted in the next month)
    b, p = ob(acc), op(acc)
    for m in sorted(set(b.date.dt.to_period('M').dropna()) | set(p.date.dt.to_period('M').dropna())):
        b, p = ob(acc), op(acc)
        gb = b[b.date.dt.to_period('M').isin([m, m + 1])]; gp = p[p.date.dt.to_period('M').isin([m, m + 1])]
        if len(gb) and len(gp) and abs(gb.amount.sum() - gp.balance.sum()) <= 1.00:
            add('MONTH2', gb.bid, gp.pid, f'{m}-{m + 1}: {len(gp)} PGRE line(s) = {len(gb)} bank lines in total')

B['group'] = None; P['group'] = None
for i, g in enumerate(G):
    B.loc[g['bids'], 'group'] = i; P.loc[g['pids'], 'group'] = i
pd.to_pickle(dict(groups=pd.DataFrame(G), bank=B, pgre=P), E + r'\match.pkl')
S = pd.DataFrame({'bank_total': B.groupby('Account').amount.sum(), 'pgre_total': P.groupby('Account').balance.sum(),
                  'bank_open': B[B.group.isna()].groupby('Account').amount.agg(['size', 'sum']).rename(columns={'size': 'n_b', 'sum': 'open_b'}).n_b,
                  'open_bank_amt': B[B.group.isna()].groupby('Account').amount.sum(),
                  'pgre_open': P[P.group.isna()].groupby('Account').size(), 'open_pgre_amt': P[P.group.isna()].groupby('Account').balance.sum(),
                  'round': pd.DataFrame(G).groupby('acc')['diff'].sum()}).fillna(0).round(2)
S['check'] = (S.pgre_total - S.open_pgre_amt - S['round'] + S.open_bank_amt - S.bank_total).round(2)
print(pd.DataFrame(G).groupby('rule').size().to_string()); print(S.to_string())
