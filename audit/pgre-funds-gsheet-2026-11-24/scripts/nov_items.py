"""November reconciling items: what explains PG Funds vs PGRE per account since the agreed 31-Oct cut-off.

31-Oct (reports/PGD-Bank-Reconciliation-31Oct2026.xlsx): every bank agrees PG Funds = PGRE to <= 0.24.
So today's gap = PG Funds lines after 31-Oct that PGRE lacks, minus PGRE lines after 31-Oct that PG Funds lacks.
Pairing: same account, same amount, dates within 7 days, one-to-one (owner duplicate rule, 19 Nov).
Every account PG Funds tracks also gets one 'Difference not itemised' row = PG Funds balance - PGRE now - items, so
PGRE + open items = PG Funds at upload. Items close in the sheet when a PGRE line newer than SNAPSHOT_LINE matches.
usage: python nov_items.py <funds_stmt.pkl from parse_funds.py> <out.csv> <sheet_rows.json>
"""
import sys, pandas as pd
from ro import call
from pgd_ledger import PGF_BAL as PGF, PGF as NAMES

CUT = pd.Timestamp('2026-10-31')
PG = {'PBR1_UBL - UBL Corporate 0002 0079 2321': 4641, 'PBR1_FAB - FAB Corporate 1191326168792001': 4642,
      'PBR2_MSHQ - Mashreq Corporate 019120193327': 4259, 'PRY_UBL - UBL Corporate 200892368': 6510, 'PH_UBL - UBL 200924609': 6504,
      'PGI_MSHQ - PGI Mashreq 019120193753 (OPS + CAP)': 2375, 'PGI_MSHQ_USD - PGI Mashreq USD': 2165,
      'PBR1 Escrow - RAK 0333346067001': 4650, 'PBR1 Retention - RAK': 4651, 'PBR2 Escrow - Mashreq 019500000682': 4260,
      'PBR2 Retention - Mashreq': 4261, 'PRY Escrow - UBL 200930376': 6513, 'PRY Retention - UBL': 6753,
      'Cash Account - group cash book': 717}

SNAP = call('account.move.line', 'search_read', [], ['id'], order='id desc', limit=1)[0]['id']   # before the PGRE read
S = pd.read_pickle(sys.argv[1])
S = S[(S.date > CUT) & S.Account.isin(PG)].assign(acc=lambda d: d.Account.map(PG))
L = pd.DataFrame(call('account.move.line', 'search_read',
                      [('account_id', 'in', list(PG.values())), ('parent_state', '=', 'posted'), ('date', '>', '2026-10-31')],
                      ['id', 'move_id', 'date', 'account_id', 'name', 'ref', 'partner_id', 'balance'],
                      context={'allowed_company_ids': [1, 2, 3, 4, 5, 6, 7]}))
L['acc'] = L.account_id.str[0]; L['date'] = pd.to_datetime(L.date); L['amount'] = L.balance.round(2)
L['entry'] = L.move_id.str[1]; L['party'] = L.partner_id.apply(lambda p: p[1] if p else '')

rows = []
for acc, name in {v: k for k, v in PG.items()}.items():
    s = S[S.acc == acc].sort_values('date').to_dict('records'); g = L[L.acc == acc].sort_values('date').to_dict('records')
    used = set()
    for x in s:
        m = next((y for y in g if y['id'] not in used and abs(y['amount'] - x['amount']) < 0.005 and abs((y['date'] - x['date']).days) <= 7), None)
        if m:
            used.add(m['id'])
        else:
            rows.append(dict(account=NAMES[acc][1], acc_id=acc, side='In PG Funds, not in PGRE', date=x['date'].date(),
                             amount=x['amount'], reference=f"{x['sheet']} row {x['row']}", detail=' / '.join(str(v) for v in (x['desc'], x['party'], x['unit']) if v)))
    for y in g:
        if y['id'] not in used:
            rows.append(dict(account=NAMES[acc][1], acc_id=acc, side='In PGRE, not in PG Funds', date=y['date'].date(),
                             amount=-y['amount'], reference=y['entry'], line_id=y['id'], detail=' / '.join(str(v) for v in (y['name'], y['ref'], y['party']) if v)))
# PG Funds balance at upload (FUNDS POSITION / sheet totals, same values as pgfunds_sheet.py) -> leftover per account
now = {a['account_id'][0]: a['balance'] for a in call('account.move.line', 'read_group', [('account_id', 'in', list(PGF)), ('parent_state', '=', 'posted')],
                                                       ['balance:sum'], ['account_id'], context={'allowed_company_ids': [1, 2, 3, 4, 5, 6, 7]}, lazy=False)}
R = pd.DataFrame(rows)
for acc, pg in PGF.items():
    left = round(pg - now.get(acc, 0) - R.loc[R.acc_id == acc, 'amount'].sum(), 2)
    if abs(left) >= 0.005:
        rows.append(dict(account=NAMES[acc][1], acc_id=acc, side='Difference not itemised', date=pd.Timestamp('2026-10-31').date(), amount=left,
                         reference='PG Funds upload 24-Nov', detail='PG Funds balance - PGRE - listed items (includes any gap at 31-Oct)'))
R = pd.DataFrame(rows)
# escrow retention: the bank moves it line by line, PGRE books one transfer at month end -> close by the month-end entry
RET = {4650: 4651, 4651: 4651, 4260: 4261, 4261: 4261, 6513: 6753, 6753: 6753}
r = R.acc_id.isin(RET) & R.detail.astype(str).str.lower().str.contains('reten') & (R.side != 'Difference not itemised')
R.loc[r, 'side'] = 'Retention - booked at month end'
R.loc[r, 'line_id'] = R.loc[r, 'acc_id'].map(RET)
R.to_csv(sys.argv[2], index=False)
import json
clean = lambda v: ("'" + v) if isinstance(v, str) and v[:1] in '=+-@' else v
json.dump({'snapshot_line': SNAP, 'rows': [[r.account, int(r.acc_id), r.side, r.date.isoformat(), float(r.amount), clean(str(r.reference)),
                                             clean(str(r.detail)[:60]), int(r.line_id) if pd.notna(getattr(r, 'line_id', None)) else ''] for r in R.itertuples()]},
          open(sys.argv[3], 'w'), separators=(',', ':'))
print('snapshot line', SNAP, 'rows', len(R))
gap = R.groupby('account').amount.sum().round(2)
print(R.groupby(['account', 'side']).amount.agg(['size', 'sum']).round(2).to_string())
print('\nexplained gap (PG Funds - PGRE) per account:\n' + gap.to_string())
