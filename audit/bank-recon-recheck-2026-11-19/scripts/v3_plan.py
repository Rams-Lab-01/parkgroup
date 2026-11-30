"""Decide the v3 changes to the 18-Nov register, consistently: per proven line-level match (match.py strong rules), the register rows that
touch only that match (CANCEL of its PGRE lines + RECORD of its bank lines) are neutralised together - and only when their impacts net to
<= AED 1.00 (the register merely re-books money that is already correct). Everything else keeps its action; notes come from the recheck."""
import re, pandas as pd
E = r'C:\Parkgroup Data\audit\bank-recon-recheck-2026-11-19\evidence'
R = pd.read_pickle(E + r'\reg.pkl'); M = pd.read_pickle(E + r'\match.pkl'); B, P, G = M['bank'], M['pgre'], M['groups']
F = pd.read_pickle(E + r'\final.pkl').drop_duplicates('ID').set_index('ID')
STRONG = {'E7', 'E45', 'E120', 'SPL-P', 'SPL-B'}   # month-sum matches (SUM-B/SUM-P) are re-booking only - left to the owner (batch 2)
MONTHLY = {'SUM-B', 'SUM-P', 'MONTH', 'MONTH2'}
RULE = {'MONTH': 'month-end entries = the bank lines of the month (charges / fees / retention)', 'MONTH2': 'month-end entries = the bank lines of two months', 'E7': 'same amount, same week', 'E45': 'same amount within 45 days', 'E120': 'same amount, date differs', 'SPL-P': 'one bank line split over several PGRE receipts',
        'SPL-B': 'one PGRE line = several bank lines (charge + VAT / split)', 'SUM-B': 'month-end entry = sum of bank lines of the month', 'SUM-P': 'bank line = sum of PGRE lines of the month'}
X = 'Impact on bank GL (AED)'
R['lids'] = R['PGRE line id(s)'].map(lambda v: [int(x) for x in re.findall(r'\d+', str(v))] if pd.notna(v) else [])
R['srows'] = R['Statement row(s)'].map(lambda v: [int(x) for x in re.findall(r'\d+', str(v))] if pd.notna(v) else [])
pid_of = dict(zip(P.id, P.pid)); bid_of = dict(zip(zip(B.Account, B.row), B.bid))
gp = {p: g for g, row in G.iterrows() for p in row.pids}; gb = {b: g for g, row in G.iterrows() for b in row.bids}
touch = {}                       # group -> register row indexes touching it
for i, r in R.iterrows():
    gs = set()
    if r.Action == 'CANCEL': gs |= {gp.get(pid_of.get(l)) for l in r.lids}
    if r.Action == 'RECORD': gs |= {gb.get(bid_of.get((r.Account, x))) for x in r.srows}
    if r.Action in ('CANCEL', 'RECORD'): R.at[i, 'gs'] = str(sorted(gs, key=str))
    for g in gs:
        if g is not None: touch.setdefault(g, []).append(i)
new = {}
for g, idx in touch.items():
    row = G.loc[g]
    monthly_ok = row.rule in MONTHLY and len(row.bids) and B.loc[row.bids].gl.astype(str).str.lower().str.contains('charge|reten|fee').all()
    if row.rule not in STRONG and not monthly_ok: continue   # owner 19-Nov: charges / fees / retention are booked at month end by category - a month-sum match is correct
    rr = R.loc[idx]
    # every touched row must lie wholly inside this group
    if any(R.at[i, 'gs'] != str([g]) for i in idx): continue
    if abs(rr[X].sum()) > 1.00: continue
    bb = B.loc[row.bids]; moves = ', '.join(sorted(set(P.loc[row.pids].move)))[:200]
    pr = f"bank {', '.join(f'{s} row {x} {d:%d-%b-%Y} {a:,.2f}' for s, x, d, a in zip(bb.sheet, bb.row, bb.date, bb.amount))[:300]} = PGRE {moves} ({RULE[row.rule]})"
    for i in idx:
        word = 'DO NOT CANCEL - real bank money' if R.at[i, 'Action'] == 'CANCEL' else 'DROP - this bank line is already in PGRE; recording it again would double it'
        new[i] = ('NO ENTRY - SUPPORTED', 'PROVEN', 0.0, f'RECHECK 19-Nov: {word}. {pr}. The register rows on this bank line net to {rr[X].sum():,.2f}.')
out = []
for i, r in R.iterrows():
    if i in new: a, c, x, n = new[i]
    elif r.Action == 'CANCEL' and r.ID in F.index:
        v = F.final[r.ID]; a = c = x = None
        if v == 'DECIDE ONE OF TWO': c = 'NEEDS DOCUMENT'; n = 'RECHECK 19-Nov: the register cancels this AND the entry it names as the original - cancel at most ONE of the two; the custodian / document decides'
        elif v == 'CANCEL CONFIRMED': n = 'RECHECK 19-Nov: cancel confirmed - ' + F.proof_final[r.ID][:300]
        elif v == 'ALREADY CANCELLED': n = 'RECHECK 19-Nov: already cancelled in PGRE - ' + F.proof_final[r.ID]
        elif v.startswith('DO NOT CANCEL'): n = ('RECHECK 19-Nov: DO NOT CANCEL - ' + F.proof_final[r.ID][:300] + '. Not changed here because the bank line is new since this register '
                                               '(PGD-Funds 19-Nov) or the register uses it elsewhere - see PGD-Bank-Reconciliation-Statements-19Nov2026.xlsx')
        else: n = 'RECHECK 19-Nov: no bank line found for this entry (single, split or month sum) - source document first; not yet proof the entry is wrong'
    else: continue
    out.append(dict(i=i, ID=r.ID, Account=r.Account, old_action=r.Action, old_conf=r.Confidence, old_impact=r[X], new_action=a, new_conf=c, new_impact=x, note=n))
C = pd.DataFrame(out); C.to_pickle(E + r'\v3_changes.pkl')
chg = C[C.new_action.notna()]
print(chg.groupby(['old_action', 'new_action']).agg(rows=('ID', 'size'), old_impact=('old_impact', 'sum')).round(2).to_string())
print('confidence only:', int((C.new_action.isna() & C.new_conf.notna()).sum()), '| notes only:', int((C.new_action.isna() & C.new_conf.isna()).sum()))
d = (chg.new_impact - chg.old_impact).groupby(chg.Account).sum().round(2)
print('\nchange of projected balance per account (must be ~0):'); print(d.to_string())
k = F.loc[F.index.intersection(chg.ID)]; print('\nchanged CANCEL rows by recheck verdict:'); print(k.final.value_counts().to_string())
