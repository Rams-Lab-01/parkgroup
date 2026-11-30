"""Park Group bank reconciliation as at 31-Oct-2026 (cut-off agreed in the 19-Nov meeting), one sheet per bank:
ledger -> sections -> balance as per recon -> bank -> variance (layout of the reference recon file, Park Group names only).

Labels (owner 19-Nov):
  Unposted receipts / payments  = entered in PGRE but still DRAFT (approval or other step needed before posting); draft ref given.
  Not yet recorded in the system = on the bank statement, no PGRE entry at all (neither posted nor draft).
  Entries to cancel / rectify   = posted in PGRE, no bank line; reference number entry by entry.
  Duplicates                    = both reference numbers: the one to cancel and the one that stays.
  Recorded differently in PGRE  = account agrees with the bank at 31-Oct; PGRE booked the same money as lump / month-end /
                                  split entries, so lines do not pair one by one. No entry needed for the balance.
Inputs: evidence/match.pkl, pgre_drafts.pkl, cash_vouchers.pkl, reg.pkl, final.pkl. Every total is a formula; variance 0.00."""
import re, pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter as CL

E = r'C:\Parkgroup Data\audit\bank-recon-recheck-2026-11-19\evidence'
OUT = r'C:\Parkgroup Data\reports\PGD-Bank-Reconciliation-31Oct2026.xlsx'
CUT = pd.Timestamp('2026-10-31'); CASH = 'Cash Account - group cash book'
DELETED_DRAFTS = {36295, 36296}                       # deleted in PGRE 19-Nov on owner instruction
M = pd.read_pickle(E + r'\match.pkl'); B, P, G = M['bank'], M['pgre'], M['groups']
D = pd.read_pickle(E + r'\pgre_drafts.pkl'); D = D[~D.move_id.isin(DELETED_DRAFTS) & (D.date <= CUT)]
R = pd.read_pickle(E + r'\reg.pkl'); CV = pd.read_pickle(E + r'\cash_vouchers.pkl'); F = pd.read_pickle(E + r'\final.pkl')
read_at = P.read_at.iloc[0]
company = R.groupby('Account')['Company (post in)'].agg(lambda s: s.value_counts().index[0]).to_dict()
company['PGI_MSHQ_USD - PGI Mashreq USD'] = 'PARK I N V PROPERTIES LLC'
SHEET = {'PBR1_UBL': 'PBR1 UBL', 'PBR1_FAB': 'PBR1 FAB', 'PBR1 Escrow': 'PBR1 ESCROW', 'PBR1 Retention': 'PBR1 RETENTION',
         'PBR2_MSHQ': 'PBR2 MSHQ', 'PBR2 Escrow': 'PBR2 ESCROW', 'PBR2 Retention': 'PBR2 RETENTION', 'PRY_UBL': 'PRY UBL',
         'PRY Escrow': 'PRY ESCROW', 'PRY Retention': 'PRY RETENTION', 'PH_UBL': 'PH UBL', 'PGI_MSHQ_USD': 'PGI MSHQ USD', 'PGI_MSHQ -': 'PGI MSHQ'}
sheet_of = lambda a: next(v for k, v in SHEET.items() if a.startswith(k))
NAVY = PatternFill('solid', fgColor='203068'); PANEL = PatternFill('solid', fgColor='F2F4F8'); YEL = PatternFill('solid', fgColor='FFF2CC')
WH = Font(bold=True, color='FFFFFF'); B1 = Font(bold=True); I9 = Font(italic=True, size=9)
TH = Side(style='thin', color='BFBFBF'); BOX = Border(top=TH, bottom=TH, left=TH, right=TH)
NUM = '#,##0.00;[Red](#,##0.00);"-"'; DF = 'DD-MMM-YYYY'

def inb(df): return (df.date <= CUT) | df.date.isna()
G['in'] = [(inb(B.loc[g.bids]).all() if g.bids else True) and ((P.loc[g.pids].date <= CUT).all() if g.pids else True) for g in G.itertuples()]
G['any'] = [(inb(B.loc[g.bids]).any() if g.bids else False) or ((P.loc[g.pids].date <= CUT).any() if g.pids else False) for g in G.itertuples()]
assert not (G['any'] & ~G['in']).any(), 'a matched group straddles the cut-off'
def lab(p): return p['name'] if isinstance(p['name'], str) else (p.ref if isinstance(p.ref, str) else '')

# ---- duplicates (recheck 19-Nov, proven: more PGRE postings of the amount than bank lines) -> the entry that stays
DUP = F[F.final.isin(['CANCEL CONFIRMED', 'DECIDE ONE OF TWO']) & F.line_id.isin(P.id)]
dup_ids = set(DUP.line_id)
used = set()     # one kept entry pairs with one duplicate only
def kept_of(line_id):
    x = P[P.id == line_id].iloc[0]
    c = P[(P.Account == x.Account) & (P.balance == x.balance) & (P.id != line_id) & ~P.id.isin(dup_ids | used) & ((P.date - x.date).abs().dt.days <= 7)].copy()
    if not len(c): return ''
    c['k'] = (c.date - x.date).abs().dt.days - 100 * (c.partner_id_n.fillna('') == (x.partner_id_n or ''))
    k = c.sort_values('k').iloc[0]
    if 'DECIDE' not in DUP.loc[DUP.line_id == line_id, 'final'].iloc[0]: used.add(k.id)
    return f'{k.move} ({k.date:%d-%b-%Y})'
DUP = DUP.merge(P[['id', 'date']], left_on='line_id', right_on='id', suffixes=('', '_p')).sort_values('date_p')
# owner 19-Nov: always check the bank statement - two real payments of the same amount on the same date are possible.
# A posting is a duplicate only if PGRE has MORE postings of that amount than the bank has lines (same day, else +/-7 days).
def window(acc, amt, day, days):
    b = B[(B.Account == acc) & (B.amount == amt) & ((B.date - day).abs().dt.days <= days)]
    p = P[(P.Account == acc) & (P.balance == amt) & ((P.date - day).abs().dt.days <= days)]
    return b, p
DUPEV, NOTDUP = {}, set()
for d in DUP.itertuples():
    x = P[P.id == d.line_id].iloc[0]
    if x.Account == CASH:     # no statement for cash: decided by the custodian / signed vouchers
        DUPEV[d.line_id] = 'same amount posted again within 7 days (cash: no statement - check the vouchers)'; continue
    b7, p7 = window(x.Account, x.balance, x.date, 7)
    if len(p7) <= len(b7):                 # the statement shows as many lines as PGRE postings -> not a duplicate
        NOTDUP.add(d.line_id); continue
    b0, p0 = window(x.Account, x.balance, x.date, 0)
    days, b, p = (0, b0, p0) if len(p0) > len(b0) and len(b0) > 0 else (7, b7, p7)
    when = f'on {x.date:%d-%b-%Y}' if days == 0 else f'within 7 days of {x.date:%d-%b-%Y}'
    rows_ = ', '.join(f'row {r}' for r in b.row) or 'none'
    DUPEV[d.line_id] = (f'{when} the bank shows {len(b)} line(s) of {x.balance:,.2f} ({rows_}), PGRE has {len(p)} postings '
                        f'({"; ".join(p.move)})')
DUP = DUP[~DUP.line_id.isin(NOTDUP)]; dup_ids = set(DUP.line_id)
print('duplicate flags dropped after the bank-statement check:', len(NOTDUP), sorted(P[P.id.isin(NOTDUP)].move))
DUPTXT = {}
for d in DUP.itertuples():
    keep = kept_of(d.line_id)
    if not keep:   # nearest same-amount posting is > 7 days away: take the other postings the recheck listed (31-day window)
        keep = '; '.join(s.strip() for s in str(d.pgre_postings).split(';') if s.strip() and not s.strip().startswith(d.move + ' '))
    bank = DUPEV[d.line_id]
    if d.final == 'DECIDE ONE OF TWO':
        DUPTXT[d.line_id] = (keep, f'Posted twice - {bank}. Cancel ONE of {d.move} / {keep or "its pair"}; custodian / document decides which.')
    else:
        DUPTXT[d.line_id] = (keep, f'Duplicate of {keep or "another posting"} - {bank}. Cancel {d.move}, keep {keep or "the other"}.')
# owner 19-Nov: fees (admin fee, Oqood, DLD...) are invoiced separately but a client may pay them in ONE transfer -> fee postings are
# judged at client / unit level on the statement (fee_check.py), which overrides the same-amount count above for those lines.
FC = pd.read_pickle(E + r'\fee_check.pkl')
for f in FC[~FC.verdict.str.startswith('NOT A FEE')].itertuples():
    if f.verdict == 'DUPLICATE':
        DUPTXT[f.line_id] = (f.kept, f'Duplicate of {f.kept} (client-level check: {f.evidence}). The client receipts against the invoices equal the statement, '
                                     f'so {f.move} (no partner) is a second posting of the same money - cancel {f.move}, keep {f.kept.split(" (")[0]}.')
    elif f.verdict == 'DECIDE ONE OF TWO':
        DUPTXT[f.line_id] = (f.kept, f'Posted twice (client-level check: {f.evidence}). Cancel ONE of {f.move} / {f.kept}; the document decides which.')
    else:
        DUPTXT[f.line_id] = ('', f'Possible duplicate - check the document first ({f.verdict}; {f.evidence}).')
DL = P[P.id.isin(DUPTXT) & (P.date <= CUT)].copy()      # every duplicate to list on its bank sheet (also ones inside matched groups)
DL['dup'] = DL.id.map(lambda i: DUPTXT[i][0]); DL['todo'] = DL.id.map(lambda i: DUPTXT[i][1]); DL['ref'] = DL.move; DL['amt'] = DL.balance
DL['rem'] = [f'{lab(r)[:80]} (line {r.id})' for _, r in DL.iterrows()]
dup_ids = set(DUPTXT)

# ---- items per bank account
items = []
def add(**k): items.append(dict(dict(dup='', draft=''), **k))
for acc in sorted((set(B.Account) | set(P.Account)) - {CASH}):
    b = B[(B.Account == acc) & inb(B) & B.group.isna()].copy(); p = P[(P.Account == acc) & (P.date <= CUT) & P.group.isna()]
    gin = G[(G.acc == acc) & G['in']]; d = D[D.Account == acc]
    # draft entries (unposted) and the bank lines they cover: same month, same total
    covered = set()
    for mid, dm in d.groupby('move_id'):
        cand = b[b.date.dt.to_period('M') == dm.date.iloc[0].to_period('M')]
        cand = cand[cand.amount * dm.balance.sum() > 0]
        assert abs(cand.amount.sum() - dm.balance.sum()) <= 0.01, f'draft {mid} does not tie to the bank lines of its month'
        covered |= set(cand.bid)
        for x in dm.itertuples():
            add(acc=acc, sec='A' if x.balance > 0 else 'B', date=x.date, ref=f'PGRE draft id {mid} ({x.move_id_n})', party=str(x.partner_id_n or '')[:40],
                rem=f'{x.name} (line {x.id})', amt=x.balance, draft=f'draft {mid}', todo=f'Entered by {x.create_uid_n}, not yet posted - approve and post the draft (it equals the bank lines below)')
        for x in cand.itertuples():
            add(acc=acc, sec='Bx', date=x.date, ref=f'{x.sheet} row {x.row}', party=str(x.party or '')[:40], rem=str(x.desc or '')[:120], amt=x.amount,
                draft=f'draft {mid}', todo=f'Covered by unposted PGRE draft {mid}')
    b = b[~b.bid.isin(covered)]
    intr = p[p.Account.str.contains('Retention') & p.apply(lambda r: 'INTEREST' in lab(r).upper(), axis=1)]
    for _, x in intr.iterrows():
        add(acc=acc, sec='H', date=x.date, ref=x.move, party='', rem=f'{lab(x)[:100]} (line {x.id}, {x.journal_id_n})', amt=x.balance,
            todo='Interest credited by the bank on the retention account - correct in PGRE, no entry. PGD-Funds carries only the transfers from escrow; '
                 + ('UBL statement 200930369 Oct-2026 confirms: opening 49,135.75, closing 67,998.22 = PGRE. ' if acc.startswith('PRY Retention') else '')
                 + 'Add the interest line to PGD-Funds.')
    p = p[~p.id.isin(intr.id)]
    gap = P[(P.Account == acc) & (P.date <= CUT)].balance.sum() + d.balance.sum() - B[(B.Account == acc) & inb(B)].amount.sum() - intr.balance.sum()
    off = abs(gap) <= 1.00          # agrees once drafts are posted -> remaining open lines are the same money recorded differently
    for x in b.itertuples():
        sec = 'Fb' if off else ('C' if x.amount > 0 else 'D')
        add(acc=acc, sec=sec, date=x.date, ref=f'{x.sheet} row {x.row}', party=str(x.party or '')[:40], rem=str(x.desc or '')[:120], amt=x.amount,
            todo=('Recorded differently in PGRE (lump / month-end / split entry) - no entry needed for the balance' if off else 'Not yet recorded in the system - record it in PGRE'))
    for _, x in p.iterrows():
        dk = DUPTXT.get(x.id)
        add(acc=acc, sec='Fp' if off else 'E', date=x.date, ref=x.move, party=str(x.partner_id_n or '')[:40], rem=f'{lab(x)[:100]} (line {x.id}, {x.journal_id_n})',
            amt=x.balance, dup=dk[0] if dk else '',
            todo=(dk[1] + (' This account agrees with the bank at 31-Oct, so a bank line of the same money is not recorded: cancel only together with recording that line.' if off else '')) if dk
            else ('Lump / month-end / split entry covering bank lines of this account - no entry needed for the balance' if off else 'Posted in PGRE, no bank line - check the document, then cancel this entry'))
    for g in gin[gin.rule == 'BULK'].itertuples():
        assert off, 'bulk gap on an account that does not agree'
        add(acc=acc, sec='Fk', date=None, ref=', '.join(sorted(set(P.loc[g.pids].move)))[:200], party='', rem=g.note, amt=g.diff,
            todo='Lump vouchers and their bulk reversal - part of the same money recorded differently; no entry needed for the balance')
    for g in gin[(gin.rule != 'BULK') & (gin['diff'].abs() >= 0.005)].itertuples():
        add(acc=acc, sec='G', date=None, ref=g.rule, party='', rem=g.note, amt=g.diff, todo='Rounding (<= AED 1.00) - no entry')
I = pd.DataFrame(items).sort_values(['acc', 'sec', 'date'], na_position='last').reset_index(drop=True)
SECN = {'A': 'A Unposted receipts (draft in PGRE)', 'B': 'B Unposted payments (draft in PGRE)', 'Bx': 'B- bank lines covered by the draft',
        'C': 'C Not yet recorded - receipts', 'D': 'D Not yet recorded - payments / charges', 'E': 'E Entries to cancel / rectify',
        'Fb': 'F Recorded differently - bank lines', 'Fp': 'F Recorded differently - PGRE entries', 'Fk': 'F Recorded differently - bulk reversal gap', 'G': 'G Rounding', 'H': 'H Bank interest not on PGD-Funds'}
NI = len(I) + 1
SUMIF = lambda acc, sec: f'SUMIFS(ITEMS!$G$2:$G${NI},ITEMS!$A$2:$A${NI},"{acc}",ITEMS!$B$2:$B${NI},"{SECN[sec]}")'

wb = Workbook(); rep = wb.active; rep.title = 'REPORT'
def sign_block(ws, r, cols=(1, 3, 4, 6)):
    for t, col in zip(('Prepared by:', 'Reviewed by:', 'Checked by:', 'Approved by:'), cols):
        ws.cell(r, col, t).font = B1; ws.cell(r + 2, col, '______________________'); ws.cell(r + 3, col, 'Name / signature / date').font = Font(size=8, italic=True)
def put_lines(ws, r, xs, cols=('date', 'ref', 'party', 'rem', 'amt', 'todo')):
    for y in xs.itertuples():
        for i, k in enumerate(cols, 1):
            v = getattr(y, k); v = v.date() if k == 'date' and pd.notna(v) else (None if k == 'date' else v)
            c = ws.cell(r, i, v); c.border = BOX; c.alignment = Alignment(wrap_text=(k == 'todo'), vertical='top')
            if k == 'date': c.number_format = DF
            if k == 'amt': c.number_format = NUM
        r += 1
    return r

TITLE = [('A', 'Unposted receipts: entered in PGRE as draft, not yet posted (approval pending)', 'add'),
         ('B', 'Unposted payments / charges: entered in PGRE as draft, not yet posted (approval pending)', 'add'),
         ('C', 'Not yet recorded in the system: receipts on the bank statement, no PGRE entry', 'add'),
         ('D', 'Not yet recorded in the system: payments / charges on the bank statement, no PGRE entry', 'add'),
         ('E', 'Entries to cancel / rectify: posted in PGRE, no bank line (reference entry by entry)', 'less')]
rows = []
for acc in sorted((set(B.Account) | set(P.Account)) - {CASH}, key=lambda a: list(SHEET.values()).index(sheet_of(a))):
    ws = wb.create_sheet(sheet_of(acc)); x = I[I.acc == acc]
    for i, w in enumerate([12, 30, 28, 60, 15, 72], 1): ws.column_dimensions[CL(i)].width = w
    ws['A1'] = company.get(acc, ''); ws['A1'].font = Font(bold=True, size=15, color='FFFFFF'); ws['A1'].fill = NAVY; ws.merge_cells('A1:F1')
    ws['A2'] = f'Bank Reconciliation - {acc} - as at 31-Oct-2026'; ws['A2'].font = Font(bold=True, size=12); ws.merge_cells('A2:F2')
    ws['A3'] = f'Bank: PGD-Funds.xlsx (19-Nov-2026), lines dated up to 31-Oct-2026.  Ledger: PGRE posted entries dated up to 31-Oct-2026, read {read_at}.'
    ws['A3'].font = I9; ws.merge_cells('A3:F3')
    ws['A5'] = 'Balance as per Ledger (PGRE, posted entries)'; ws['A5'].font = B1; ws['A5'].fill = PANEL; ws.merge_cells('A5:D5')
    ws['E5'] = round(P[(P.Account == acc) & (P.date <= CUT)].balance.sum(), 2); ws['E5'].number_format = NUM; ws['E5'].font = B1
    r = 7
    for i, h in enumerate(['Date', 'Voucher / bank row', 'Party', 'Remarks', 'AED', 'What to do'], 1):
        c = ws.cell(r, i, h); c.font = B1; c.fill = PANEL; c.border = BOX
    r += 1; ref = {}
    for sec, title, sign in TITLE:
        xs = x[x.sec == sec]
        ws.cell(r, 1, f'{title}  ({sign})').font = B1; ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)
        tot = ws.cell(r, 5); tot.font = B1; tot.number_format = NUM; ref[sec] = f'E{r}'; r += 1
        if len(xs):
            r0 = r; r = put_lines(ws, r, xs); tot.value = f'=SUM(E{r0}:E{r - 1})'
            if sec == 'B' and (x.sec == 'Bx').any():
                bx = x[x.sec == 'Bx']
                ws.cell(r, 4, f'Bank lines covered by the draft(s): {len(bx)} line(s), {bx.amt.sum():,.2f} - listed in sheet ITEMS').font = I9; r += 1
        else:
            tot.value = 0; ws.cell(r, 4, 'none').font = I9; r += 1
    # F: recorded differently (agrees at 31-Oct)
    ws.cell(r, 1, 'Recorded differently in PGRE: same money booked as lump / month-end / split entries (no entry needed)  (net)').font = B1
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4); ftot = ws.cell(r, 5); ftot.font = B1; ftot.number_format = NUM; ref['F'] = f'E{r}'; r += 1
    fr = []
    for sec, t, s in [('Fb', 'Bank lines not paired one by one', ''), ('Fp', 'PGRE entries not paired one by one (less)', '-'), ('Fk', 'Lump vouchers reversed in bulk - gap (less)', '-')]:
        n = int((x.sec == sec).sum()); ws.cell(r, 2, f'{n} line(s)'); ws.cell(r, 4, t + ' - listed in sheet ITEMS').font = I9
        c = ws.cell(r, 5, f'={s}{SUMIF(acc, sec)}'); c.number_format = NUM; fr.append(f'E{r}'); r += 1
    ftot.value = '=' + '+'.join(fr)
    dups = DL[DL.Account == acc].sort_values('date')
    if len(dups):
        ws.cell(r, 1, f'Duplicates found in PGRE ({len(dups)}) - both reference numbers; this account agrees at 31-Oct, so each is offset by a bank line not yet recorded').font = Font(bold=True, color='C00000')
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6); r += 1
        for i, h in enumerate(['Date', 'Entry to cancel', 'Entry that stays', 'Remarks', 'AED', 'What to do'], 1):
            c = ws.cell(r, i, h); c.font = B1; c.fill = PANEL; c.border = BOX
        r = put_lines(ws, r + 1, dups, cols=('date', 'ref', 'dup', 'rem', 'amt', 'todo'))
    ws.cell(r, 1, 'Rounding inside matched entries (PGRE - bank)  (less)').font = B1; ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)
    c = ws.cell(r, 5, '=' + SUMIF(acc, 'G')); c.number_format = NUM; c.font = B1; ref['G'] = f'E{r}'
    ws.cell(r + 1, 4, f'{int((x.sec == "G").sum())} matched group(s) with cents difference - listed in sheet ITEMS').font = I9; r += 3
    out = [('Balance as per Recon', f"=E5+{ref['A']}+{ref['B']}+{ref['C']}+{ref['D']}-{ref['E']}+{ref['F']}-{ref['G']}", PANEL),
           ('Balance as per Bank Statement at 31-Oct-2026', f'=E{r + 6}+E{r + 7}', PANEL), ('Variance', f'=E{r + 1}-E{r}', YEL)]
    for i, (t, v, f) in enumerate(out):
        ws.cell(r + i, 1, t).font = B1; ws.cell(r + i, 1).fill = f; ws.merge_cells(start_row=r + i, start_column=1, end_row=r + i, end_column=4)
        c = ws.cell(r + i, 5, v); c.number_format = NUM; c.font = B1
    ws.cell(r + 4, 1, 'Difference ledger - bank before reconciling items').font = I9; ws.cell(r + 4, 5, f'=E5-E{r + 1}').number_format = NUM
    ws.cell(r + 6, 1, 'Bank: balance as per PGD-Funds at 31-Oct-2026').font = I9
    ws.cell(r + 6, 5, round(B[(B.Account == acc) & inb(B)].amount.sum(), 2)).number_format = NUM
    ws.cell(r + 7, 1, 'Bank: interest credited on the account, not carried on PGD-Funds (listed in sheet ITEMS)').font = I9
    ws.cell(r + 7, 5, '=' + SUMIF(acc, 'H')).number_format = NUM
    for y in x[x.sec == 'H'].itertuples():
        ws.cell(r + 7, 6, f'{y.ref} {y.date:%d-%b-%Y} {y.amt:,.2f}; ' + str(ws.cell(r + 7, 6).value or '')).font = I9
    sign_block(ws, r + 10); ws.freeze_panes = 'A6'
    st = ('Agrees' if not len(x[x.sec.isin(['A', 'B', 'C', 'D', 'E'])]) else 'Items to post / record / cancel')
    if (x.sec.isin(['Fb', 'Fp', 'Fk'])).any(): st += ' - lines recorded differently (same money)'
    rows.append((acc, ws.title, ref, r, st, len(dups)))

rep['A1'] = 'PARK GROUP - BANK RECONCILIATION SUMMARY AS AT 31-OCT-2026'; rep['A1'].font = Font(bold=True, size=15, color='FFFFFF'); rep['A1'].fill = NAVY; rep.merge_cells('A1:O1')
rep['A2'] = (f'Bank: PGD-Funds.xlsx (19-Nov-2026), lines up to 31-Oct-2026.  Ledger: PGRE live, posted entries up to 31-Oct-2026 (read {read_at}).  '
             'Cut-off 31-Oct-2026 as agreed in the 19-Nov meeting; entries after it are not in this reconciliation.')
rep['A2'].font = I9; rep.merge_cells('A2:O2')
H = ['Company', 'Bank account', 'Bank balance 31-Oct', 'Ledger balance 31-Oct (PGRE posted)', 'Difference (ledger - bank)', 'Unposted receipts (draft)', 'Unposted payments (draft)',
     'Not yet recorded - receipts', 'Not yet recorded - payments', 'To cancel / rectify', 'Recorded differently (net)', 'Rounding', 'Balance as per recon', 'Variance', 'Status', 'Duplicates listed']
for i, h in enumerate(H, 1):
    c = rep.cell(4, i, h); c.font = WH; c.fill = NAVY; c.alignment = Alignment(wrap_text=True, vertical='top'); c.border = BOX
for n, (acc, sh, ref, r, st, nd) in enumerate(rows, 5):
    q = f"'{sh}'!"
    vals = [company.get(acc, ''), acc, f'={q}E{r + 1}', f'={q}E5', f'=D{n}-C{n}'] + [f'={q}{ref[k]}' for k in 'ABCDEFG'] + [f'={q}E{r}', f'={q}E{r + 2}', st, nd or None]
    for i, v in enumerate(vals, 1):
        c = rep.cell(n, i, v); c.border = BOX
        if 3 <= i <= 14: c.number_format = NUM
        if i == 15 and st.startswith('Items'): c.fill = YEL
t = 5 + len(rows); rep.cell(t, 2, 'TOTAL').font = B1
for i in list(range(3, 15)) + [16]:
    c = rep.cell(t, i, f'=SUM({CL(i)}5:{CL(i)}{t - 1})'); c.number_format = NUM if i < 16 else '0'; c.font = B1; c.border = BOX
for i, w in enumerate([32, 40, 15, 15, 13, 12, 12, 12, 12, 12, 13, 10, 15, 10, 42, 10], 1): rep.column_dimensions[CL(i)].width = w
rep.row_dimensions[4].height = 58
NOTES = ['Labels: Unposted = entered in PGRE as a draft, approval or another step needed before posting (draft reference given). Not yet recorded = on the bank statement, '
         'no PGRE entry at all. To cancel / rectify = posted in PGRE with no bank line, listed entry by entry. Duplicates = both references (entry to cancel and entry that stays).',
         'Recorded differently: the account agrees with the bank at 31-Oct; PGRE booked the same money as lump, month-end or split entries, so lines do not pair one by one. '
         'No entry is needed for the balance. Where a duplicate sits inside such an account, a bank line of the same money is also not recorded - fix both together.',
         'Balance as per recon = ledger + unposted drafts + not yet recorded - to cancel + recorded differently (net) - rounding. Variance must be 0.00.',
         'Bank charges, fees and retention are booked at month end as the required entries, each by its category (owner rule). From 01-Jan-2025 the VAT on bank charges must go to VAT Input '
         '(PGD-Bank-Reconciliation-Statements-19Nov2026.xlsx, sheet VAT ON BANK CHARGES).',
         'PBR1 FAB: PGRE drafts 36295 / 36296 (Minimum Balance Charge 350.00 + VAT 17.50, 30-Nov-2024) were DELETED on 19-Nov with their To-Dos (owner instruction) - '
         'already recorded and posted in MISC/2024/10/0092 (367.50).',
         'After the cut-off (not in this reconciliation): PBR2 MSHQ PDC 000011 4,200.00 posted twice in Nov - BNK5/2026/00002 and PBNK5/2026/00003, the bank shows one; cancel one.',
         'Cash is not a bank account: see sheet CASH (custodian count and signed vouchers, owner rule).']
for i, s in enumerate(NOTES):
    c = rep.cell(t + 2 + i, 1, s); c.font = Font(size=9); c.alignment = Alignment(wrap_text=True, vertical='top')
    rep.merge_cells(start_row=t + 2 + i, start_column=1, end_row=t + 2 + i, end_column=16); rep.row_dimensions[t + 2 + i].height = 28
sign_block(rep, t + 11, (1, 4, 8, 13)); rep.freeze_panes = 'C5'

# ---- CASH: ledger vs custodian count; payments with no signed voucher; duplicates with both references
cs = wb.create_sheet('CASH', 1); C = CV[CV.date <= CUT].sort_values('date')
for i, w in enumerate([12, 22, 28, 60, 15, 46, 18], 1): cs.column_dimensions[CL(i)].width = w
cs['A1'] = company.get(CASH, 'PARK GROUP INVESTMENT LLC'); cs['A1'].font = Font(bold=True, size=15, color='FFFFFF'); cs['A1'].fill = NAVY; cs.merge_cells('A1:G1')
cs['A2'] = 'Cash Reconciliation - group cash (Cash, Cash in Hand, Cash-AJ, OLD Cash AJ) - as at 31-Oct-2026'; cs['A2'].font = Font(bold=True, size=12); cs.merge_cells('A2:G2')
cs['A3'] = 'Owner rule: cash needs no bank line. Receipt: validated by the custodian. Payment: only the voucher signed by the recipient, attached to the PGRE entry.'
cs['A3'].font = I9; cs.merge_cells('A3:G3')
cs['A5'] = 'Balance as per Ledger (PGRE, posted) at 31-Oct-2026'; cs['E5'] = round(C.balance.sum(), 2)
cs['A6'] = 'Cash count by custodian at 31-Oct-2026 (enter)'; cs['E6'].fill = YEL
cs['A7'] = 'Variance (count - ledger)'; cs['E7'] = '=IF(E6="","",E6-E5)'
for r_ in (5, 6, 7):
    cs.cell(r_, 1).font = B1; cs.merge_cells(f'A{r_}:D{r_}'); cs.cell(r_, 5).number_format = NUM; cs.cell(r_, 5).font = B1
ST = C.groupby('status').balance.agg(['size', 'sum'])
for i, h in [(1, 'Cash entries up to 31-Oct-2026'), (5, 'AED'), (6, 'Entries')]:
    c = cs.cell(9, i, h); c.font = B1; c.fill = PANEL
for n, (s, v) in enumerate(ST.iterrows(), 10):
    cs.cell(n, 1, s); cs.merge_cells(f'A{n}:D{n}'); cs.cell(n, 5, round(v['sum'], 2)).number_format = NUM; cs.cell(n, 6, int(v['size']))
    if s.startswith('OPEN'): cs.cell(n, 1).fill = YEL
r = 11 + len(ST)
cd = C[C.id.isin(dup_ids)]
cs.cell(r, 1, f'Posted twice in PGRE ({len(cd)}) - both reference numbers').font = Font(bold=True, color='C00000'); cs.merge_cells(f'A{r}:D{r}'); r += 1
for i, h in enumerate(['Date', 'Entry to cancel', 'Entry that stays', 'Remarks', 'AED', 'What to do', 'Signed voucher?'], 1):
    c = cs.cell(r, i, h); c.font = B1; c.fill = PANEL; c.border = BOX
r += 1
for p in cd.itertuples():
    keep, txt = DUPTXT[p.id]; l_ = p.name if isinstance(p.name, str) else (p.ref if isinstance(p.ref, str) else '')
    txt += ' Cash rule: a payment stands only with its own voucher signed by the recipient; a receipt only if the custodian confirms two receipts.'
    for i, v in enumerate([p.date.date(), p.move, keep, f'{l_[:90]} (line {p.id})', p.balance, txt, 'attached' if p.n_att else 'none'], 1):
        c = cs.cell(r, i, v); c.border = BOX; c.alignment = Alignment(wrap_text=(i == 6), vertical='top')
        if i == 1: c.number_format = DF
        if i == 5: c.number_format = NUM
    r += 1
r += 1; op_ = C[C.status.str.startswith('OPEN')]
cs.cell(r, 1, 'Payments with no signed voucher attached in PGRE - attach the voucher signed by the recipient').font = B1; cs.merge_cells(f'A{r}:D{r}')
cs.cell(r, 5, f'=SUM(E{r + 2}:E{r + 1 + len(op_)})').number_format = NUM; cs.cell(r, 5).font = B1; r += 1
for i, h in enumerate(['Date', 'PGRE entry', 'Party', 'Remarks', 'AED', 'Paid to / other side of the entry', 'Last edited by'], 1):
    c = cs.cell(r, i, h); c.font = B1; c.fill = PANEL; c.border = BOX
r0 = r + 1
for n, p in enumerate(op_.itertuples(), r0):
    l_ = p.name if isinstance(p.name, str) else (p.ref if isinstance(p.ref, str) else '')
    for i, v in enumerate([p.date.date(), p.move, str(p.partner_id_n or '')[:40], f'{l_[:100]} (line {p.id}, {p.journal_id_n})', p.balance, p.cp[:120], p.write_uid_n], 1):
        c = cs.cell(n, i, v); c.border = BOX
        if i == 1: c.number_format = DF
        if i == 5: c.number_format = NUM
sign_block(cs, r0 + len(op_) + 2); cs.freeze_panes = 'A9'

it = wb.create_sheet('ITEMS')
IH = ['Bank account', 'Section', 'Date', 'Voucher / bank row', 'Party', 'Remarks', 'AED', 'Duplicate: entry that stays', 'Draft', 'What to do']
for i, h in enumerate(IH, 1): c = it.cell(1, i, h); c.font = WH; c.fill = NAVY
for n, x in enumerate(I.itertuples(), 2):
    for i, v in enumerate([x.acc, SECN[x.sec], x.date.date() if pd.notna(x.date) else None, x.ref, x.party, x.rem, x.amt, x.dup or None, x.draft or None, x.todo], 1):
        c = it.cell(n, i, v)
        if i == 3: c.number_format = DF
        if i == 7: c.number_format = NUM
for i, w in enumerate([40, 36, 12, 34, 28, 60, 14, 26, 12, 90], 1): it.column_dimensions[CL(i)].width = w
it.freeze_panes = 'A2'; it.auto_filter.ref = f'A1:J{NI}'

# ---- A4 print layout (every sheet): landscape, one page wide, repeated table header, page numbers, body text 9 pt
import math
from openpyxl.worksheet.properties import PageSetupProperties
WIDTHS = {'REPORT': [24, 26, 13, 13, 12, 11, 11, 11, 11, 11, 12, 9, 13, 9, 28, 8],
          'CASH': [11, 18, 22, 42, 13, 40, 14], 'ITEMS': [24, 22, 11, 22, 20, 40, 13, 18, 10, 46]}
WRAPCOLS = {'REPORT': {1, 2, 15}, 'CASH': {2, 3, 4, 6}, 'ITEMS': {1, 2, 4, 5, 6, 8, 10}}
for ws in wb.worksheets:
    bank = ws.title not in WIDTHS
    for i, w in enumerate(WIDTHS.get(ws.title, [11, 24, 22, 44, 14, 50]), 1): ws.column_dimensions[CL(i)].width = w
    wrap = WRAPCOLS.get(ws.title, {2, 3, 4, 6})
    merged = {c for rng in ws.merged_cells.ranges for row in ws.iter_rows(min_row=rng.min_row, max_row=rng.max_row,
                                                                         min_col=rng.min_col, max_col=rng.max_col) for c in row}
    for row in ws.iter_rows():
        lines = 1
        for c in row:
            if isinstance(c.value, str) and c.value.strip().lower() == 'nan': c.value = None   # empty partner read as NaN
            if c.value is None: continue
            f = c.font
            if not f.sz or f.sz == 11: c.font = Font(name='Calibri', size=9, bold=f.b, italic=f.i, color=f.color)
            head = (ws.title == 'ITEMS' and c.row == 1)
            if c in merged or (c.row < 4 and not head): continue
            if (c.column in wrap or head) and not isinstance(c.value, (int, float)):
                c.alignment = Alignment(wrap_text=True, vertical='top', horizontal=c.alignment.horizontal)
                w = ws.column_dimensions[CL(c.column)].width   # ~1.1 chars of 9 pt Calibri per width unit (word wrap loses some)
                lines = max(lines, sum(math.ceil(max(1, len(s)) / (w * 1.1)) for s in str(c.value).split('\n')))
            else:
                c.alignment = Alignment(wrap_text=c.alignment.wrap_text, vertical='top', horizontal=c.alignment.horizontal)
        if lines > 1 and not ws.row_dimensions[row[0].row].height: ws.row_dimensions[row[0].row].height = 12 * lines + 2
    ws.page_setup.paperSize = ws.PAPERSIZE_A4; ws.page_setup.orientation = 'landscape'
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.page_setup.fitToWidth = 1   # short sheets on one page so the signature block stays with the figures
    ws.page_setup.fitToHeight = 1 if ws.title == 'REPORT' or (bank and ws.max_row <= 60) else 0
    ws.page_margins.left = ws.page_margins.right = 0.4; ws.page_margins.top, ws.page_margins.bottom = 0.75, 0.6
    ws.page_margins.header = ws.page_margins.footer = 0.3; ws.print_options.horizontalCentered = True
    ws.sheet_view.showGridLines = False
    ws.oddHeader.left.text = '&"Calibri,Bold"&9Park Group'
    ws.oddHeader.right.text = '&"Calibri"&9Bank Reconciliation as at 31-Oct-2026  |  &A'
    ws.oddFooter.left.text = f'&"Calibri"&8Ledger: PGRE posted entries, read {read_at}  |  Bank: PGD-Funds.xlsx'
    ws.oddFooter.right.text = '&"Calibri"&8Page &P of &N'
    if ws.title == 'REPORT': ws.print_title_rows = '4:4'
    elif ws.title == 'ITEMS': ws.print_title_rows = '1:1'
    elif bank: ws.print_title_rows = '7:7'
wb.save(OUT)
print('written', OUT); print(I.groupby(['acc', 'sec']).amt.agg(['size', 'sum']).round(2).to_string())
print('duplicates with no partner found:', [k for k, v in DUPTXT.items() if not v[0]])
