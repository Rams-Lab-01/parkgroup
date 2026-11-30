"""Batch 1 = simplest JVs: PROVEN bank charges / VAT on charges that are on the statement but not in PGRE.
Draft only. Date = the bank statement date. Accounts/journals = what PGRE already uses for bank charges on that bank."""
import pickle, re, sys, pandas as pd
REG = sys.argv[1]; OUT = sys.argv[2]
R = pd.read_excel(REG, sheet_name='REGISTER', header=3)
z = pickle.load(open('acts.pkl', 'rb')); S = z['S']
D = {(a, int(r)): (d, dt, amt) for a, r, d, dt, amt in zip(S.Account, S.row, S.Description, S.Date, S.amt)}
G = pickle.load(open('live_meta.pkl', 'rb'))['G']
BANKACC = {grp: aid for aid, (grp, name, co) in G.items() if not grp.startswith('Cash')}
# PGRE practice (live 18-Nov, posted bank-charge entries): company -> (Bank Payments journal, Bank Charges account)
PRACTICE = {'PARK REAL ESTATE DEVELOPMENT LLC OPC': (3, 189, 4772), 'PBR REAL ESTATE DEVELOPMENT LLC OPC': (4, 202, 4387),
            'PARK I N V PROPERTIES LLC': (7, 226, 2300), 'PARK HOMES INTERNATIONAL REAL ESTATE LLC': (1, 234, 6439),
            'PARK RESIDENCY REAL ESTATE DEVELOPMENT LLC': (6, 218, 2776)}
p = 'Responsible (posts, verifies, attaches)'
s = R[(R.Confidence == 'PROVEN') & (R['Month total out vs bank?'] == 'YES') & (R.Action == 'RECORD')
      & ~R.Account.str.startswith('Cash') & R['Linked rows'].isna() & (R['Impact on bank GL (AED)'].abs().between(0.005, 1000))]
rows = []
for x in s.itertuples():
    srows = [int(v) for v in str(x._14).split(', ') if v.strip().isdigit()]
    if len(srows) != 1: continue
    desc, dt, amt = D[(x.Account, srows[0])]
    if not re.search(r'CHARGE|CHG|FEE|COMMISSION|VAT|VALUE ADDED|SUBSCRIPTION|TELEX', str(desc), re.I): continue
    co = x._4; cid, jid, chg = PRACTICE[co]
    vat = bool(re.search(r'\bVAT\b|VALUE ADDED', str(desc), re.I))
    bank_id = BANKACC[x.Account] if x.Account in BANKACC else None
    rows.append(dict(register_id=x.ID, account=x.Account, company_id=cid, company=co, journal_id=jid, date=pd.Timestamp(dt).date(),
                     stmt_row=srows[0], stmt_desc=desc, amount=round(amt, 2), bank_account_id=[k for k, v in G.items() if v[0] == x.Account],
                     counter='VAT Input (to confirm live)' if vat else 'Bank Charges', counter_account_id=None if vat else chg,
                     responsible=getattr(x, '_29'), reviewer=getattr(x, '_31'),
                     ref=f'{x.ID} bank {"VAT on charges" if vat else "charges"} per statement row {srows[0]}: {desc}'))
B = pd.DataFrame(rows)
O = z['O']
MORN = O.assign(d=O.Date.dt.date, a=O.amt.round(2)).groupby(['Account', 'd', 'a']).size().to_dict()
B['morning_posted'] = [MORN.get((a, d, m), 0) for a, d, m in zip(B.account, B.date, B.amount)]
# VAT on charges must be 5% of a charge on the same statement, same date
SD = S.assign(d=S.Date.dt.date)
def vat_ok(x):
    if not x.counter.startswith('VAT'): return 'n/a'
    same = SD[(SD.Account == x.account) & (SD.d == x.date) & (SD.row != x.stmt_row)]
    hit = same[(same.amt.round(2) * 0.05 - x.amount).abs() <= 0.011]
    return f'OK: 5% of {hit.amt.iloc[0]:,.2f} (row {int(hit.row.iloc[0])})' if len(hit) else 'NO 5% charge found on that date'
B['vat_check'] = [vat_ok(x) for x in B.itertuples()]
print(B.vat_check.str[:5].value_counts().to_dict())
def extract(x):
    same = SD[(SD.Account == x.account) & (SD.d == x.date)].sort_values('row')
    out = ['Bank statement extract (PGD-Funds statements, sheet ' + x.account + ') - all lines dated ' + str(x.date),
           'Row,Date,Description,Amount (AED),Running balance (AED),In PGRE on 18-Nov?,PGRE entry (reference)']
    for r in same.itertuples():
        out.append(f'{int(r.row)},{r.d},"{str(r.Description).replace(chr(34), chr(39))}",{r.amt:.2f},{getattr(r, "_8", "")},'
                   + ('NO - this draft' if int(r.row) == x.stmt_row else ('yes' if not r.open else 'no')) + ',' + ' '.join(r.matched_to if isinstance(r.matched_to, list) else []))
    return chr(10).join(out)
B['extract'] = [extract(x) for x in B.itertuples()]
CHG = r'CHARGE|CHG|FEE|COMMISSION|VAT|VALUE ADDED|SUBSCRIPTION|TELEX'
REGID = {(a, int(r)): i for a, r, i in zip(B.account, B.stmt_row, B.register_id)}
def related(x):
    """VAT -> the charge line printed just before it; charge -> the transaction printed just before it (banks print them in that order)."""
    acc = SD[(SD.Account == x.account)].set_index('row')
    vat = x.counter.startswith('VAT')
    for k in range(1, 4):
        r = x.stmt_row - k
        if r not in acc.index or acc.loc[r, 'd'] != x.date: break
        y = acc.loc[r]; desc = str(y.Description)
        if vat and abs(round(y.amt, 2) * 0.05 - x.amount) <= 0.011 and not re.search(r'VAT|VALUE ADDED', desc, re.I):
            pass
        elif not vat and not re.search(CHG, desc, re.I):
            pass
        else:
            continue
        what = ('the charge' if vat else 'the transaction') + f' on statement row {r} ({desc}, {y.amt:,.2f})'
        names = y.matched_to if isinstance(y.matched_to, list) else []
        if names: return f'{", ".join(names[:4])} - holds {what}'
        if (x.account, r) in REGID: return f'none in PGRE - {what} is in this batch as {REGID[(x.account, r)]}'
        return f'none in PGRE - {what} is not in PGRE either'
    return ''
B['related'] = [related(x) for x in B.itertuples()]
B['ref'] = [r + (f' | related: {rel.split(" - ")[0]}' if rel else '') for r, rel in zip(B.ref, B.related)]
assert B.date.notna().all(), 'every draft needs the statement date'
B.to_excel(OUT, index=False); print(len(B), B.responsible.value_counts().to_dict(), B.counter.value_counts().to_dict(), B.date.min(), B.date.max())
print(B.groupby('account').amount.agg(['size', 'sum']).round(2).to_string())
