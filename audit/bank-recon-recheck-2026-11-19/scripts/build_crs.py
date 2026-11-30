"""Bank reconciliation statements per bank, in the layout of the reference 'UPDATED CRS.xlsx' (SD RECON / SD-SUM style).

Inputs: evidence/match.pkl (match.py), evidence/pgre_drafts.pkl, evidence/reg.pkl (18-Nov register), evidence/final.pkl (19-Nov cancel recheck),
        the 17-Nov report statement rows (to flag bank lines that are new since the register).
Every section total, the balance as per recon and the variance are Excel formulas over the listed lines.
"""
import re, datetime as dt, pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

E = r'C:\Parkgroup Data\audit\bank-recon-recheck-2026-11-19\evidence'
OUT = r'C:\Parkgroup Data\reports\PGD-Bank-Reconciliation-Statements-19Nov2026.xlsx'
M = pd.read_pickle(E + r'\match.pkl'); B, P, G = M['bank'], M['pgre'], M['groups']
D = pd.read_pickle(E + r'\pgre_drafts.pkl'); D = D[~D.move_id.isin({36295, 36296})]; R = pd.read_pickle(E + r'\reg.pkl'); F = pd.read_pickle(E + r'\final.pkl')
REP = pd.read_excel(r'C:\Parkgroup Data\PGD-Bank-Reconciliation-Report-17Nov2026.xlsx', sheet_name='Bank Statement Transactions', header=3)
old_rows = set(zip(REP.Account, REP['Sheet row']))
read_at = P.read_at.iloc[0]

# register cross-reference: PGRE line id -> (ID, action); (account, statement row) -> (ID, action)
reg_line, reg_row = {}, {}
for r in R.itertuples():
    for x in re.findall(r'\d+', str(r[10])) if pd.notna(r[10]) else []: reg_line.setdefault(int(x), (r.ID, r.Action))
    for x in re.findall(r'\d+', str(r[14])) if pd.notna(r[14]) else []: reg_row.setdefault((r.Account, int(x)), (r.ID, r.Action))
verdict = dict(zip(F.line_id, F.final))
company = R.groupby('Account')['Company (post in)'].agg(lambda s: s.value_counts().index[0]).to_dict()
company['PGI_MSHQ_USD - PGI Mashreq USD'] = 'PARK I N V PROPERTIES LLC'
SHEET = {'PBR1_UBL': 'PBR1 UBL', 'PBR1_FAB': 'PBR1 FAB', 'PBR1 Escrow': 'PBR1 ESCROW', 'PBR1 Retention': 'PBR1 RETENTION',
         'PBR2_MSHQ': 'PBR2 MSHQ', 'PBR2 Escrow': 'PBR2 ESCROW', 'PBR2 Retention': 'PBR2 RETENTION', 'PRY_UBL': 'PRY UBL',
         'PRY Escrow': 'PRY ESCROW', 'PRY Retention': 'PRY RETENTION', 'PH_UBL': 'PH UBL', 'PGI_MSHQ_USD': 'PGI MSHQ USD',
         'PGI_MSHQ -': 'PGI MSHQ', 'Cash Account': 'CASH'}
def sheet_of(acc): return next(v for k, v in SHEET.items() if acc.startswith(k))

BLUE = PatternFill('solid', fgColor='9CC2E5'); GREY = PatternFill('solid', fgColor='F2F2F2'); YEL = PatternFill('solid', fgColor='FFF2CC')
B1 = Font(bold=True); TH = Side(style='thin', color='BFBFBF'); BOX = Border(top=TH, bottom=TH, left=TH, right=TH)
NUM = '#,##0.00;[Red](#,##0.00);"-"'
COLS = ['Date', 'Voucher / bank row', 'Party', 'Remarks', 'AED', 'Register ID (18-Nov)', 'What to do', 'New since register?']
WID = [12, 26, 30, 60, 16, 16, 58, 12]

def draft_for(b):
    d = D[(D.Account == b.Account) & (D.balance == b.amount) & ((D.date - b.date).abs().dt.days <= 10)] if pd.notna(b.date) else D.iloc[0:0]
    return d.iloc[0] if len(d) else None

def bank_todo(b, drafted):
    reg = reg_row.get((b.Account, int(b.row)))
    if drafted is not None: return f"Post PGRE draft {drafted.move_id_n} ({drafted.date:%d-%b-%Y}) - it equals this bank line"
    gl = str(b.gl or '').strip(); g = gl.lower()
    if b.amount > 0 and 'collection' in g: act = 'Record the customer receipt in PGRE against the unit invoice'
    elif 'reten' in g: act = 'Record the retention transfer in PGRE (escrow <-> retention)'
    elif 'interbank' in g or 'internal' in g or 'transfer' in g: act = 'Record the internal transfer in PGRE (both bank accounts)'
    elif 'charge' in g: act = 'Record the bank charge in PGRE'
    else: act = ('Record the receipt in PGRE' if b.amount > 0 else 'Record the payment in PGRE') + (f' ({gl})' if gl else '')
    if reg and reg[1] == 'RECORD': act += f' - register row {reg[0]}'
    return act

def pgre_todo(p):
    v = verdict.get(p.id); reg = reg_line.get(p.id)
    if v == 'CANCEL CONFIRMED': return 'Cancel in PGRE - proven: more PGRE postings than bank lines (recheck 19-Nov)'
    if v == 'DECIDE ONE OF TWO': return 'Cancel ONLY ONE of the pair - the register cancels both; custodian / document decides'
    if v and v.startswith('DO NOT CANCEL'): return 'Do not cancel - ' + v.split(' - ', 1)[1].lower()
    if reg and reg[1] == 'AMEND': return f'Amend in PGRE (date/amount) - register row {reg[0]}'
    if reg and reg[1] == 'RECLASS': return f'Reclass to the right bank account - register row {reg[0]}'
    return 'No bank line found - check the source document before cancelling' + (f' (register row {reg[0]})' if reg else '')

wb = Workbook(); summ = wb.active; summ.title = 'SUMMARY'
summary_rows = []
CASH = 'Cash Account - group cash book'      # owner rule 19-Nov: cash is not reconciled to a statement - own sheet below
G = G[G.acc != CASH]
for acc in sorted((set(B.Account) | set(P.Account)) - {CASH}, key=lambda a: list(SHEET).index(next(k for k in SHEET if a.startswith(k)))):
    ws = wb.create_sheet(sheet_of(acc))
    for i, w in enumerate(WID, 1): ws.column_dimensions[get_column_letter(i)].width = w
    b_all, p_all = B[B.Account == acc], P[P.Account == acc]
    last = b_all.date.max()
    ws['A1'] = company.get(acc, ''); ws['A1'].font = Font(bold=True, size=16); ws['A1'].fill = BLUE; ws.merge_cells('A1:H1')
    ws['A2'] = f'Bank Reconciliation - {acc}'; ws['A2'].font = Font(bold=True, size=12); ws.merge_cells('A2:H2')
    ws['A3'] = (f"Bank: PGD-Funds.xlsx (19-Nov-2026 13:51), last statement line {last:%d-%b-%Y}.   Ledger: PGRE live, posted entries only, read {read_at}.")
    ws['A3'].font = Font(italic=True, size=9); ws.merge_cells('A3:H3')
    ws['A4'] = 'Balance as per Ledger (PGRE)'; ws['A4'].font = B1; ws['A4'].fill = BLUE; ws.merge_cells('A4:D4')
    ws['E4'] = round(p_all.balance.sum(), 2); ws['E4'].number_format = NUM; ws['E4'].font = B1
    row = 6; refs = {}

    def section(key, title, sign_word, items):
        global row
        ws.cell(row, 1, title).font = B1; ws.cell(row, 1).fill = BLUE; ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=4)
        tot = ws.cell(row, 5); tot.font = B1; tot.number_format = NUM; tot.fill = BLUE
        ws.cell(row, 6, sign_word).font = Font(italic=True, size=9)
        hdr = row + 1
        for i, h in enumerate(COLS, 1):
            c = ws.cell(hdr, i, h); c.font = B1; c.fill = GREY; c.border = BOX
        r0 = hdr + 1; r = r0
        for it in items:
            for i, v in enumerate(it, 1):
                c = ws.cell(r, i, v); c.border = BOX
                if i == 5: c.number_format = NUM
                if i == 1 and isinstance(v, (dt.date, pd.Timestamp)): c.number_format = 'DD-MMM-YYYY'
            r += 1
        if not items: ws.cell(r, 4, 'none'); r += 1
        tot.value = f'=SUM(E{r0}:E{max(r0, r - 1)})'; refs[key] = f'E{row}'
        row = r + 1

    bo = b_all[b_all.group.isna()].sort_values('date'); po = p_all[p_all.group.isna()].sort_values('date')
    drafted = {b.bid: draft_for(b) for b in bo.itertuples()}
    def bline(b):
        return [b.date.date() if pd.notna(b.date) else None, f'{b.sheet} row {b.row}', str(b.party or '')[:40], str(b.desc or '')[:120],
                b.amount, (reg_row.get((acc, int(b.row))) or ('',))[0], bank_todo(b, drafted[b.bid]), 'NEW' if (acc, b.row) not in old_rows else '']
    def pline(p):
        lab = p['name'] if isinstance(p['name'], str) else (p.ref if isinstance(p.ref, str) else '')
        return [p.date.date(), p.move, str(p.partner_id_n or '')[:40], f"{lab[:100]} (line {p.id}, {p.journal_id_n})",
                p.balance, (reg_line.get(p.id) or ('',))[0], pgre_todo(p), '']
    dr = [b for b in bo.itertuples() if drafted[b.bid] is not None]
    section('draft', 'Unposted (draft in PGRE, approval pending): on the bank, entered in PGRE as a draft, not yet posted', 'add', [bline(b) for b in dr])
    section('rec', 'Not yet recorded in the system: receipts on the bank statement, no PGRE entry', 'add', [bline(b) for b in bo.itertuples() if b.amount > 0 and drafted[b.bid] is None])
    section('pay', 'Not yet recorded in the system: payments / charges on the bank statement, no PGRE entry', 'add (negative)', [bline(b) for b in bo.itertuples() if b.amount < 0 and drafted[b.bid] is None])
    section('prec', 'Entries to cancel / rectify: receipts posted in PGRE with no bank line (reference entry by entry)', 'less', [pline(p) for _, p in po[po.balance > 0].iterrows()])
    section('ppay', 'Entries to cancel / rectify: payments posted in PGRE with no bank line (reference entry by entry)', 'less (negative = add back)', [pline(p) for _, p in po[po.balance < 0].iterrows()])
    gb_ = G[(G.acc == acc) & (G.rule == 'BULK')]
    section('bulk', 'Lump vouchers reversed in bulk: gap still on the ledger (one entry for the gap)', 'less',
            [[None, ', '.join(sorted(set(P.loc[g.pids].move)))[:200], '', g.note, g.diff, ', '.join(sorted({(reg_line.get(i) or ('',))[0] for i in P.loc[g.pids].id} - {''}))[:60],
              'Pass one entry for the gap only - do not cancel the bulk reversal or the lumps', ''] for g in gb_.itertuples()])
    gr = G[(G.acc == acc) & (G['diff'].abs() >= 0.005) & (G.rule != 'BULK')]
    section('rnd', 'Rounding inside matched groups (PGRE total - bank total)', 'less',
            [[None, g.rule, '', g.note, g.diff, '', 'Rounding only - no entry needed (<= AED 1.00 per group)', ''] for g in gr.itertuples()])
    lines = [('Balance as per Recon', f"=E4+{refs['draft']}+{refs['rec']}+{refs['pay']}-{refs['prec']}-{refs['ppay']}-{refs['bulk']}-{refs['rnd']}"),
             ('Balance as per Bank Statement', round(b_all.amount.sum(), 2)), ('Variance', f'=E{row + 1}-E{row}')]
    for i, (t, v) in enumerate(lines):
        ws.cell(row + i, 1, t).font = B1; ws.cell(row + i, 1).fill = BLUE if i < 2 else YEL
        ws.merge_cells(start_row=row + i, start_column=1, end_row=row + i, end_column=4)
        c = ws.cell(row + i, 5, v); c.number_format = NUM; c.font = B1
    ws.freeze_panes = 'A5'
    summary_rows.append((acc, company.get(acc, ''), ws.title, refs, row, last))

# SUMMARY (SD-SUM style): one block row per bank, all formulas pointing at the bank sheets
summ['A1'] = 'PARK GROUP - BANK RECONCILIATION SUMMARY'; summ['A1'].font = Font(bold=True, size=16); summ['A1'].fill = BLUE; summ.merge_cells('A1:N1')
summ['A2'] = f'Bank: PGD-Funds.xlsx (19-Nov-2026 13:51)   Ledger: PGRE live posted entries, read {read_at}.   Every figure links to the bank sheet.'
summ['A2'].font = Font(italic=True, size=9); summ.merge_cells('A2:N2')
H = ['Bank account', 'Company', 'Statement to', 'Bank balance', 'Ledger balance (PGRE)', 'Difference (ledger - bank)', 'Unposted (draft)',
     'Not yet recorded - receipts', 'Not yet recorded - payments', 'PGRE receipts not on bank', 'PGRE payments not on bank', 'Bulk reversal gap', 'Balance as per recon', 'Variance']
for i, h in enumerate(H, 1):
    c = summ.cell(4, i, h); c.font = B1; c.fill = GREY; c.border = BOX; c.alignment = Alignment(wrap_text=True, vertical='top')
for n, (acc, co, sh, refs, row, last) in enumerate(summary_rows, start=5):
    q = f"'{sh}'!"
    vals = [acc, co, last.date(), f'={q}E{row + 1}', f'={q}E4', f'=E{n}-D{n}', f'={q}{refs["draft"]}', f'={q}{refs["rec"]}', f'={q}{refs["pay"]}',
            f'={q}{refs["prec"]}', f'={q}{refs["ppay"]}', f'={q}{refs["bulk"]}', f'={q}E{row}', f'={q}E{row + 2}']
    for i, v in enumerate(vals, 1):
        c = summ.cell(n, i, v); c.border = BOX
        if i >= 4: c.number_format = NUM
        if i == 3: c.number_format = 'DD-MMM-YYYY'
t = 5 + len(summary_rows)
summ.cell(t, 1, 'TOTAL').font = B1
for i in range(4, 15):
    L = get_column_letter(i); c = summ.cell(t, i, f'=SUM({L}5:{L}{t - 1})'); c.number_format = NUM; c.font = B1; c.border = BOX
for i, w in enumerate([44, 40, 12, 16, 16, 16, 14, 16, 16, 16, 16, 14, 16, 12], 1): summ.column_dimensions[get_column_letter(i)].width = w
summ.row_dimensions[4].height = 45
notes = ['How to read: Balance as per recon = ledger + items on the bank not yet in PGRE - items in PGRE not on the bank - rounding. Variance must be 0.00.',
         'Matched lines are not listed on the bank sheets - every pairing (bank row <-> PGRE entry, and the rule used) is in MATCH LOG.',
         'What to do: "Record" = bank line missing in PGRE; "Cancel" only where proven; "check the source document" = no bank line found, not yet proof that the entry is wrong.',
         'Recheck 19-Nov: receipts the 18-Nov register wanted to cancel as duplicates but which are real bank money (split receipts, charge+VAT) are matched here and do not appear as items.']
for i, s in enumerate(notes): summ.cell(t + 2 + i, 1, s).font = Font(size=9)
summ.freeze_panes = 'B5'

# CASH (cash_vouchers.py): receipt = custodian validates; payment = voucher signed by the recipient attached in PGRE. No statement lines.
CV = pd.read_pickle(E + r'\cash_vouchers.pkl').sort_values('date')
cs = wb.create_sheet('CASH')
cs['A1'] = company.get(CASH, 'PARK GROUP INVESTMENT LLC'); cs['A1'].font = Font(bold=True, size=16); cs['A1'].fill = BLUE; cs.merge_cells('A1:H1')
cs['A2'] = ('Cash - owner rule 19-Nov: cash needs no bank / cash book line. Receipt: validated by the custodian, nothing more needed. '
            f'Payment: only the voucher signed by the recipient, attached to the PGRE entry. PGRE live, posted entries, read {read_at}.')
cs['A2'].alignment = Alignment(wrap_text=True); cs.merge_cells('A2:H2'); cs.row_dimensions[2].height = 45
cs['A4'] = 'Balance as per Ledger (PGRE cash accounts)'; cs['A4'].font = B1; cs['A4'].fill = BLUE; cs.merge_cells('A4:D4')
cs['E4'] = round(CV.balance.sum(), 2); cs['E4'].number_format = NUM; cs['E4'].font = B1
for i, h in enumerate(['Status', 'Entries', 'AED'], 1): c = cs.cell(6, i, h); c.font = B1; c.fill = GREY; c.border = BOX
ST = CV.groupby('status').balance.agg(['size', 'sum'])
for n, (s, v) in enumerate(ST.iterrows(), 7):
    for i, x in enumerate([s, int(v['size']), round(v['sum'], 2)], 1):
        c = cs.cell(n, i, x); c.border = BOX
        if i == 3: c.number_format = NUM
        if s.startswith('OPEN'): c.fill = YEL
r0 = 9 + len(ST)
cs.cell(r0, 1, 'OPEN: cash payments with no signed voucher attached in PGRE').font = B1; cs.cell(r0, 1).fill = BLUE
cs.merge_cells(start_row=r0, start_column=1, end_row=r0, end_column=4)
for i, h in enumerate(['Date', 'PGRE entry', 'Party', 'Remarks', 'AED', 'Paid to / other side of the entry', 'Last edited by', 'What to do'], 1):
    c = cs.cell(r0 + 1, i, h); c.font = B1; c.fill = GREY; c.border = BOX
op_ = CV[CV.status.str.startswith('OPEN')]
for n, p in enumerate(op_.itertuples(), r0 + 2):
    lab = p.name if isinstance(p.name, str) else (p.ref if isinstance(p.ref, str) else '')
    for i, x in enumerate([p.date.date(), p.move, str(p.partner_id_n or '')[:40], f'{lab[:100]} (line {p.id}, {p.journal_id_n})', p.balance,
                           p.cp[:120], p.write_uid_n, 'Attach the voucher signed by the recipient to this PGRE entry'], 1):
        c = cs.cell(n, i, x); c.border = BOX
        if i == 1: c.number_format = 'DD-MMM-YYYY'
        if i == 5: c.number_format = NUM
cs.cell(r0, 5, f'=SUM(E{r0 + 2}:E{r0 + 1 + len(op_)})').number_format = NUM; cs.cell(r0, 5).font = B1
for i, w in enumerate([12, 22, 30, 60, 16, 50, 18, 50], 1): cs.column_dimensions[get_column_letter(i)].width = w
cs.freeze_panes = f'A{r0 + 2}'; cs.auto_filter.ref = f'A{r0 + 1}:H{r0 + 1 + len(op_)}'
summ.cell(t + 2 + len(notes), 1, f"Cash is not in this table: under the owner's cash rule it has no statement to reconcile - see sheet CASH ({len(op_)} payments still need the signed voucher).").font = Font(size=9, bold=True)

# MATCH LOG: the proof of every pairing
ml = wb.create_sheet('MATCH LOG')
hdr = ['Account', 'Rule', 'Bank rows (PGD-Funds)', 'Bank dates', 'Bank total', 'PGRE entries', 'PGRE line ids', 'PGRE total', 'Difference', 'Note']
for i, h in enumerate(hdr, 1): c = ml.cell(1, i, h); c.font = B1; c.fill = GREY
RULE = {'E7': 'same amount <= 7 days', 'E45': 'same amount <= 45 days', 'E120': 'same amount, date differs <= 120 days', 'NIL-P': 'PGRE entry + its reversal',
        'NIL-B': 'bank line + its reversal', 'SPL-P': 'several PGRE lines of one buyer = one bank line', 'SPL-B': 'one PGRE line = several bank lines (e.g. charge + VAT)',
        'SUM-B': 'one PGRE voucher = several bank lines in the month', 'SUM-P': 'one bank line = several PGRE lines in the month',
        'MONTH': 'month agrees in total (summary vouchers)', 'MONTH2': 'two months agree in total (voucher in next month)', 'BULK': 'lump vouchers + their bulk reversal (gap = item)'}
for n, g in enumerate(G.itertuples(), start=2):
    bb, pp = B.loc[g.bids], P.loc[g.pids]
    vals = [g.acc, f'{g.rule}: {RULE[g.rule]}', ', '.join(f'{s.split(" ")[0]} {r}' for s, r in zip(bb.sheet, bb.row))[:3000],
            ', '.join(sorted({f'{d:%d-%b-%Y}' for d in bb.date.dropna()}))[:500], round(bb.amount.sum(), 2),
            ', '.join(sorted(set(pp.move)))[:3000], ', '.join(map(str, pp.id))[:3000], round(pp.balance.sum(), 2), g.diff, g.note]
    for i, v in enumerate(vals, 1):
        c = ml.cell(n, i, v)
        if i in (5, 8, 9): c.number_format = NUM
for i, w in enumerate([40, 46, 40, 24, 16, 40, 30, 16, 12, 50], 1): ml.column_dimensions[get_column_letter(i)].width = w
ml.freeze_panes = 'A2'; ml.auto_filter.ref = f'A1:J{len(G) + 1}'
# VAT ON BANK CHARGES (vat_check.py): per bank account and month from the VAT start
V = pd.read_pickle(E + r'\vat_month.pkl').sort_values(['Account', 'month']); V = V[V.Account != CASH]
vs = wb.create_sheet('VAT ON BANK CHARGES', 1)
vs['A1'] = 'VAT ON BANK CHARGES - per bank account and month, from 01-Jan-2025'; vs['A1'].font = Font(bold=True, size=14); vs['A1'].fill = BLUE; vs.merge_cells('A1:L1')
vs['A2'] = ('Owner rule 19-Nov: bank charges, fees and retention are booked at month end as the required entries, each by its correct category. 2024: not VAT registered - VAT stays inside the charge (not listed). '
            'From 2025 the VAT on bank charges must be booked to VAT Input. Bank figures from PGD-Funds (GL Group Bank Charges; VAT = lines described VAT / VALUE ADDED TAX, '
            'and 5/105 of fees described INCL. VAT). PGRE figures: posted entries on that bank account and month that debit a bank-charges account (card-payment fees on the '
            'merchant account are not included). Fix = amend the charge entry of the month: move the VAT amount from Bank Charges to VAT Input.')
vs['A2'].alignment = Alignment(wrap_text=True); vs.merge_cells('A2:L2'); vs.row_dimensions[2].height = 75
H = ['Bank account', 'Month', 'Bank charges excl. VAT (statement)', 'VAT on statement', 'Charges booked in PGRE', 'VAT booked to VAT Input', 'VAT NOT recognised',
     'PGRE charge entries in month', 'How booked (dates)', 'PGRE entries', 'Statement rows', 'What to do']
for i, h in enumerate(H, 1):
    c = vs.cell(4, i, h); c.font = B1; c.fill = GREY; c.border = BOX; c.alignment = Alignment(wrap_text=True, vertical='top')
for n, v in enumerate(V.itertuples(), 5):
    todo = []
    if v.vat_not_recognised > 0.05: todo.append(f'Categorise VAT {v.vat_not_recognised:,.2f} to VAT Input (out of Bank Charges) in the {v.month} charge entries')
    if v.vat_not_recognised < -0.05: todo.append('More VAT booked than the statement shows - check')
    if v.entries_in_month == 0 and v.bank_lines: todo.append('No PGRE charge entry for this month - book the month-end entries (charge to Bank Charges, VAT to VAT Input)')
    vals = [v.Account, v.month, v.bank_charges_excl_vat, v.vat_on_statement, v.charges_booked, v.vat_booked_in_pgre, f'=D{n}-F{n}', int(v.entries_in_month),
            v.entry_dates if isinstance(v.entry_dates, str) else 'none', v.pgre_entries, f'{v.sheet} {v.bank_rows}' if isinstance(v.sheet, str) else '',
            '; '.join(todo) or 'OK']
    for i, x in enumerate(vals, 1):
        c = vs.cell(n, i, x); c.border = BOX
        if i in (3, 4, 5, 6, 7): c.number_format = NUM
        if i == 7 and v.vat_not_recognised > 0.05: c.fill = YEL
t = 5 + len(V)
vs.cell(t, 1, 'TOTAL').font = B1
for i in (3, 4, 5, 6, 7):
    L_ = get_column_letter(i); c = vs.cell(t, i, f'=SUM({L_}5:{L_}{t - 1})'); c.number_format = NUM; c.font = B1
for i, w in enumerate([40, 9, 14, 12, 14, 12, 12, 10, 34, 50, 26, 70], 1): vs.column_dimensions[get_column_letter(i)].width = w
vs.freeze_panes = 'C5'; vs.auto_filter.ref = f'A4:L{t - 1}'
wb.save(OUT); print('written', OUT, 'groups', len(G))
