"""Final verdict per CANCEL row of the 18-Nov register + workbook with the proof on every line.

Sources only: PGD-Funds (4).xlsx bank sheets (evidence/funds_stmt.pkl) and live posted PGRE lines read 19-Nov (evidence/pgre_lines.pkl).
Order of tests (first that applies wins):
 1 ALREADY CANCELLED          line no longer posted in PGRE
 2 DO NOT CANCEL - SPLIT      the line + other PGRE lines of the same buyer (+/-3 days) add up to ONE bank line (+/-7 days, <= AED 0.20)
 3 DO NOT CANCEL - CHARGE+VAT line = c * 1.05; the bank month shows at least as many (c, 0.05c) pairs (or c*1.05 lines) as PGRE has lines of that amount
 4 DO NOT CANCEL - ON BANK    bank shows at least as many lines of this exact amount as PGRE has postings (+/-7d, else +/-31d)
 5 DECIDE ONE OF TWO          register cancels both this line and its 'original' and none of 2-4 proves them: at most one can go -> custodian/document decides
 6 CANCEL CONFIRMED           bank has fewer lines of this amount near the date than PGRE has postings (the excess is proven)
 7 NOT PROVEN - DOCUMENT      no bank line of this amount (or sum) near the date; single-line and split tests cannot prove the cancel -> source document first
"""
import re, pandas as pd, numpy as np
E = r'C:\Parkgroup Data\audit\bank-recon-recheck-2026-11-19\evidence'
OUT = r'C:\Parkgroup Data\reports\PGD-Reconciliation-Cancel-Recheck-19Nov2026.xlsx'
W = pd.read_pickle(E + r'\cancel_full.pkl'); S = pd.read_pickle(E + r'\funds_stmt.pkl'); P = pd.read_pickle(E + r'\pgre_lines.pkl')
R = pd.read_pickle(E + r'\reg.pkl').set_index('ID')
S = S[S.amount.ne(0)]

def charge_vat(o):
    if o.amount >= 0: return ''
    c = round(o.amount / 1.05, 2); v = round(c * 0.05, 2)
    if abs(round(c + v, 2) - o.amount) > 0.001: return ''
    mon = pd.Timestamp(o.date).to_period('M')
    s = S[(S.Account == o.Account) & (S.date.dt.to_period('M') == mon)]
    nc, nv, nf = int((s.amount == c).sum()), int((s.amount == v).sum()), int((s.amount == o.amount).sum())
    npg = int(((P.Account == o.Account) & (P.date.dt.to_period('M') == mon) & (P.balance == o.amount)).sum())
    if nc and nv and min(nc, nv) + nf >= npg:
        rows = s[s.amount.isin([c, v])].head(6)
        return (f"{mon}: bank shows {min(nc, nv)} charge {c:,.2f} + VAT {v:,.2f} pairs, PGRE has {npg} lines of {o.amount:,.2f}. "
                f"e.g. " + '; '.join(f"{r.sheet} row {r.row} {r.date:%d-%b} {r.amount:,.2f}" for r in rows.itertuples()))
    return ''

def verdict(o):
    if o.verdict in ('ALREADY CANCELLED', 'LINE NOT FOUND'): return o.verdict, o.proof
    if o.split_proof: return 'DO NOT CANCEL - SPLIT OF ONE BANK LINE', f"{o.split_bank_row} = {o.split_entries}"
    cv = charge_vat(o)
    if cv: return 'DO NOT CANCEL - CHARGE+VAT ON BANK', cv
    if o.window_test.startswith('DISPROVEN'):
        rows = o.bank_rows_7d if o.window_test.endswith('(+/-7d)') else o.bank_rows_31d
        n = o.bank_7d if o.window_test.endswith('(+/-7d)') else o.bank_31d; p = o.pgre_7d if o.window_test.endswith('(+/-7d)') else o.pgre_31d
        return 'DO NOT CANCEL - ON BANK STATEMENT', f"bank {n} line(s) vs PGRE {p} posting(s) of {o.amount:,.2f}: {rows}"
    if o.original_also_cancelled:
        return 'DECIDE ONE OF TWO', (f"register cancels this AND its 'original' {o.register_original} - they cannot both be duplicates of each other. "
                                     f"Bank lines of {o.amount:,.2f} +/-31d: {o.bank_31d}. PGRE: {o.pgre_31d_entries}")
    if o.window_test == 'CONFIRMED - more PGRE postings than bank lines':
        return 'CANCEL CONFIRMED', (f"+/-7d: bank {o.bank_7d} vs PGRE {o.pgre_7d}; +/-31d: bank {o.bank_31d} vs PGRE {o.pgre_31d} lines of {o.amount:,.2f}. "
                                    f"Bank: {o.bank_rows_31d or 'none'} | PGRE: {o.pgre_31d_entries}")
    return 'NOT PROVEN - DOCUMENT FIRST', (f"no bank line of {o.amount:,.2f} within 31 days and no bank line equal to a split of it"
                                          + (f"; same amount in other accounts +/-7d: {o.other_accounts_7d}" if o.other_accounts_7d else ''))

W[['final', 'proof_final']] = W.apply(lambda o: pd.Series(verdict(o)), axis=1)
# the register's other rows on the same bank line (it cancels the real receipt, then RECORDs the bank line again as a new entry)
K = R[R.Action != 'CANCEL'].reset_index()
def paired(o):
    m = re.search(r'row (\d+)', o.proof_final) if o.final.startswith('DO NOT CANCEL') else None
    if not m: return ''
    k = K[(K.Account == o.Account) & (K.Action == 'RECORD') & K['Statement row(s)'].astype(str).str.contains(rf'\b{m.group(1)}\b')]
    return '; '.join(f"{r.ID} ({r.Rule}, {r[24]:,.2f})" for r in k.itertuples())
W['paired_record'] = W.apply(paired, axis=1)
W.to_pickle(E + r'\final.pkl')
drop = K[K.ID.isin({x.split(' ')[0] for v in W.paired_record for x in v.split('; ') if x})]

cols = dict(ID='Register ID', Account='Account', Rule='Register rule', Confidence='Register confidence', move='PGRE entry', line_id='PGRE line id',
            date='Entry date', amount='Amount on bank GL (AED)', kind='Receipt / payment', partner='Partner', final='Verdict 19-Nov', proof_final='Proof (bank sheet row / PGRE entries)', paired_record='Register ALSO records this bank line as a new entry (drop it too)')
T = W.assign(date=pd.to_datetime(W.date).dt.date)[list(cols)].rename(columns=cols)
order = ['DO NOT CANCEL - SPLIT OF ONE BANK LINE', 'DO NOT CANCEL - CHARGE+VAT ON BANK', 'DO NOT CANCEL - ON BANK STATEMENT', 'DECIDE ONE OF TWO',
         'CANCEL CONFIRMED', 'NOT PROVEN - DOCUMENT FIRST', 'ALREADY CANCELLED', 'LINE NOT FOUND']
summ = (W.groupby(['final', 'kind']).agg(rows=('ID', 'nunique'), amount=('amount', 'sum')).round(2).reset_index())
summ['o'] = summ.final.map({k: i for i, k in enumerate(order)}); summ = summ.sort_values(['o', 'kind']).drop(columns='o')
summ.columns = ['Verdict 19-Nov', 'Receipt / payment', 'Register rows', 'Amount on bank GL (AED)']
method = pd.DataFrame({'How this was checked': [
    'Scope: all 508 CANCEL rows of PGD-Reconciliation-Correction-Register-LIVE-18Nov2026-TEAM-v2.xlsx (one row per PGRE line).',
    'Bank side read directly from PGD-Funds (4).xlsx (saved 19-Nov 12:22), each bank sheet, every non-zero line, with its Excel row number.',
    'Check of the register bank side: every register statement line equals the same Excel row and amount in PGD-Funds (4) - 0 differences; Funds (4) has 5 newer lines (17-Nov) and 6 retention charge lines classified differently.',
    'PGRE side read live 19-Nov (read-only connection, posted entries only, cancelled shown separately) on the 16 GL accounts the register cites.',
    'Tests in order, first that applies wins: 1 already cancelled; 2 split of one bank line (same buyer, +/-3 days, sum = one bank line +/-7 days within AED 0.20); '
    '3 charge + VAT (PGRE 1.05 x charge vs bank charge and 5% VAT lines in the month); 4 bank shows as many lines of the exact amount as PGRE has postings (+/-7 / +/-31 days); '
    '5 the register cancels both this line and the entry it calls the original; 6 bank has fewer lines than PGRE postings = excess proven; 7 nothing on the bank either way = document first.',
    'Nothing was written to PGRE or Odoo. Scripts: audit/bank-recon-recheck-2026-11-19/scripts (parse_funds, fetch_pgre, verify_cancels, window_test, split_test, final).',
    'Limits: a NOT PROVEN row is not proof that the money never came - it means this check cannot see it (cash book, sums over more than 6 lines or 3 days, other accounts outside +/-7 days).']})
with pd.ExcelWriter(OUT, engine='openpyxl') as x:
    summ.to_excel(x, 'SUMMARY', index=False)
    for v, tab in [(order[0], 'DO NOT CANCEL - SPLIT'), (order[1], 'DO NOT CANCEL - CHARGE+VAT'), (order[2], 'DO NOT CANCEL - ON BANK'),
                   (order[3], 'DECIDE ONE OF TWO'), (order[4], 'CANCEL CONFIRMED'), (order[5], 'NOT PROVEN - DOCUMENT')]:
        T[T['Verdict 19-Nov'] == v].to_excel(x, tab, index=False)
    drop[['ID', 'Account', 'Action', 'Rule', 'Statement row(s)', 'Statement date', 'Statement amount (AED)', 'Impact on bank GL (AED)', 'Reason for change']].to_excel(x, 'RECORD ROWS TO DROP', index=False)
    T.to_excel(x, 'ALL CANCEL ROWS', index=False)
    method.to_excel(x, 'METHOD', index=False)
    for ws in x.book.worksheets:
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = min(90, max(10, max(len(str(c.value or '')) for c in col[:200]) + 2))
        ws.freeze_panes = 'A2'
print(summ.to_string(index=False)); print('written', OUT)
dnc = W[W.final.str.startswith('DO NOT CANCEL')]
print('DO NOT CANCEL rows', dnc.ID.nunique(), 'impact the register gave them', round(-dnc.amount.sum(), 2),
      '| paired RECORD rows', len(drop), 'their impact', round(drop['Impact on bank GL (AED)'].sum(), 2))
