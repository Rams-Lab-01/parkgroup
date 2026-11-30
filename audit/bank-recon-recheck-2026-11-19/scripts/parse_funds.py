"""Read every bank / escrow / retention / cash line straight from PGD-Funds (4).xlsx (no report in between).

Output evidence/funds_stmt.pkl: Account, sheet, row (Excel row number), date, desc, amount (+ = money in), gl, party, unit.
Retention accounts are the escrow lines whose GL Group says retention, with the sign flipped (same as the 17-Nov report).
"""
import sys, pandas as pd, openpyxl

F = sys.argv[1] if len(sys.argv) > 1 else r'C:\Parkgroup Data\PGD-Funds (4).xlsx'
# account -> (sheet, header row, date col, out col, in col)  (column titles as they appear on the header row)
MAP = {
    'PBR1_UBL - UBL Corporate 0002 0079 2321':        ('PBR1-UBL', 3, 'Trx Date', 'Outflows', 'Inflows'),
    'PBR1_FAB - FAB Corporate 1191326168792001':      ('PBR1-FAB', 2, 'TRANSACTION DATE', 'DEBIT', 'CREDIT'),
    'PBR2_MSHQ - Mashreq Corporate 019120193327':     ('PBR2-MSHQ', 2, 'TRANSACTION DATE', 'DEBIT', 'CREDIT'),
    'PBR1 Escrow - RAK 0333346067001':                ('PBR1-Escrow-RAK', 2, 'Trx Date', 'Outflows', 'Inflows'),
    'PBR2 Escrow - Mashreq 019500000682':             ('PBR2-Escrow-MSHQ', 2, 'Trx Date', 'Debit', 'Credit'),
    'PRY_UBL - UBL Corporate 200892368':              ('PRY-UBL (IC3)', 3, 'Trx Date', 'Outflows', 'Inflows'),
    'PRY Escrow - UBL 200930376':                     ('PRY-UBL (IC3) Escrow', 3, 'Trx Date', 'Outflows', 'Inflows'),
    'PH_UBL - UBL 200924609':                         ('PH-UBL', 3, 'Trx Date', 'Outflows', 'Inflows'),
    'PGI_MSHQ - PGI Mashreq 019120193753 (OPS + CAP)': ('PGI_MSHQ_PGS', 3, 'TRANSACTION DATE', 'Outflow', 'inflow'),
    'PGI_MSHQ_USD - PGI Mashreq USD':                 ('PGI_MSHQ_USD', 3, 'Trx Date', 'Outflows', 'Inflows'),
    'Cash Account - group cash book':                 ('Cash Account', 2, 'Trx Date', 'Outflows', 'Inflows'),
}
RET = {'PBR1 Escrow - RAK 0333346067001': 'PBR1 Retention - RAK',
       'PBR2 Escrow - Mashreq 019500000682': 'PBR2 Retention - Mashreq',
       'PRY Escrow - UBL 200930376': 'PRY Retention - UBL'}

wb = openpyxl.load_workbook(F, data_only=True, read_only=True)
out = []
for acc, (sh, hr, dc, oc, ic) in MAP.items():
    rows = list(wb[sh].iter_rows(values_only=True))
    hdr = [str(h).strip() if h is not None else '' for h in rows[hr - 1]]
    col = lambda name, start=0: hdr.index(name, start)
    di, oi, ii = col(dc), col(oc), col(ic)
    gi = next((i for i, h in enumerate(hdr) if h.lower().startswith('gl group')), None)
    pi = next((i for i, h in enumerate(hdr) if h.lower() in ('party name', 'customer name')), None)
    de = next((i for i, h in enumerate(hdr) if h.lower() == 'description'), None)
    ui = next((i for i, h in enumerate(hdr) if h.lower().startswith('unit')), None)
    for n, r in enumerate(rows[hr:], start=hr + 1):
        if acc.startswith('PGI_MSHQ_USD'): oi, ii = 7, 8   # AED columns (the first pair is USD)
        o = r[oi] if isinstance(r[oi], (int, float)) else 0
        i = r[ii] if isinstance(r[ii], (int, float)) else 0
        if not o and not i:
            continue
        amt = round((i or 0) - (o or 0), 2)
        rec = dict(Account=acc, sheet=sh, row=n, date=r[di], desc=r[de] if de is not None else None,
                   amount=amt, gl=r[gi] if gi is not None else None, party=r[pi] if pi is not None else None,
                   unit=r[ui] if ui is not None else None)
        out.append(rec)
        if acc in RET and 'reten' in str(rec['gl']).lower():
            out.append(dict(rec, Account=RET[acc], amount=-amt))
S = pd.DataFrame(out)
S['date'] = pd.to_datetime(S.date, errors='coerce')
S.to_pickle(sys.argv[2] if len(sys.argv) > 2 else r'C:\Parkgroup Data\audit\bank-recon-recheck-2026-11-19\evidence\funds_stmt.pkl')
print(S.groupby('Account').agg(lines=('row', 'size'), total=('amount', 'sum'), last=('date', 'max'), nodate=('date', lambda x: x.isna().sum())).round(2).to_string())
