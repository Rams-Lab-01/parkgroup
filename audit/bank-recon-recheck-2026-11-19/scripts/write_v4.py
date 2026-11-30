"""TEAM-v4 = TEAM-v3 + the owner's cash rule (19-Nov): cash is not reconciled to a statement.
Receipt validated by the custodian -> nothing more needed. Payment -> only the voucher signed by the recipient, attached in PGRE.
So every Cash row that records / cancels / amends from the cash book is set to NO ENTRY - SUPPORTED (impact 0) and the
note says what the cash rule asks for that PGRE entry. v3 is not touched."""
import re, pandas as pd, openpyxl
from openpyxl.styles import Font, PatternFill
E = r'C:\Parkgroup Data\audit\bank-recon-recheck-2026-11-19\evidence'
SRC = r'C:\Parkgroup Data\reports\PGD-Reconciliation-Correction-Register-LIVE-19Nov2026-TEAM-v3.xlsx'
DST = r'C:\Parkgroup Data\reports\PGD-Reconciliation-Correction-Register-LIVE-19Nov2026-TEAM-v4.xlsx'
C = pd.read_pickle(E + r'\cash_vouchers.pkl').set_index('id'); F = pd.read_pickle(E + r'\final.pkl')
dbl = set(F[F.final.isin(['CANCEL CONFIRMED', 'DECIDE ONE OF TWO'])].line_id)
wb = openpyxl.load_workbook(SRC); ws = wb['REGISTER']; ORANGE = PatternFill('solid', fgColor='FCE4D6')
log = []
for r in range(5, ws.max_row + 1):
    if not str(ws.cell(r, 3).value or '').startswith('Cash') or ws.cell(r, 7).value == 'NO ENTRY - SUPPORTED': continue
    ids = [int(x) for x in re.findall(r'\d+', str(ws.cell(r, 10).value or ''))]
    st = [C.status[i] for i in ids if i in C.index]
    if not ids:
        note = 'Cash rule: cash book line with no PGRE entry. Cash is not matched to the cash book - book it only if the custodian confirms the cash movement is missing in PGRE.'
        docs = None
    elif any(s.startswith('OPEN') for s in st):
        note = 'Cash rule: payment - attach the voucher signed by the recipient to the PGRE entry. No cash book line needed.'
        docs = 'Voucher signed by the recipient'
    else:
        note = 'Cash rule: ' + ('; '.join(sorted({s.split(' - ', 1)[1] for s in st})) if st else 'entry no longer posted') + ' - nothing more needed.'
        docs = None
    if set(ids) & dbl:
        note += ' Posted twice? One signed voucher supports one payment (custodian confirms one receipt) - cancel the second entry only if it has no voucher of its own.'
    old = (ws.cell(r, 1).value, ws.cell(r, 7).value, ws.cell(r, 24).value)
    ws.cell(r, 7).value = 'NO ENTRY - SUPPORTED'; ws.cell(r, 24).value = 0
    if docs: ws.cell(r, 32).value = docs; ws.cell(r, 32).fill = ORANGE
    for col in (7, 24): ws.cell(r, col).fill = ORANGE
    prev = ws.cell(r, 38).value; ws.cell(r, 38).value = 'v4 19-Nov ' + note + (f' | {prev}' if prev else '')
    log.append(old + (note,))
lg = wb.create_sheet('CASH RULE 19-NOV', 2)
lg['A1'] = 'v4 19-NOV-2026 - owner cash rule'; lg['A1'].font = Font(bold=True, size=14)
lg['A2'] = ('Cash does not need statement / cash book lines. Receipt: validated by the custodian, nothing more needed. Payment: only the voucher signed '
            'by the recipient, attached to the PGRE entry. The Cash rows below (orange in REGISTER) no longer record, cancel or amend from the cash book. '
            'The open list (payments with no voucher attached) is sheet CASH in PGD-Bank-Reconciliation-Statements-19Nov2026.xlsx.')
lg['A2'].alignment = openpyxl.styles.Alignment(wrap_text=True); lg.merge_cells('A2:E2'); lg.row_dimensions[2].height = 60
for i, h in enumerate(['ID', 'Action v3', 'Impact v3', 'Cash rule (v4)'], 1): lg.cell(4, i, h).font = Font(bold=True)
for j, v in enumerate(log, 5):
    for i, x in enumerate(v, 1): lg.cell(j, i, x)
for col, w in zip('ABCD', [14, 18, 14, 150]): lg.column_dimensions[col].width = w
sh = wb['START HERE']; sh['A2'] = (f'VERSION v4 (19-Nov-2026): owner cash rule applied to {len(log)} Cash rows (tab CASH RULE 19-NOV). ' + str(sh['A2'].value).replace('VERSION v3 (19-Nov-2026): ', 'v3: '))
wb.save(DST)
L = pd.DataFrame(log, columns=['ID', 'act', 'imp', 'note'])
print(len(L), L.groupby('act').imp.agg(['size', 'sum']).round(2).to_string()); print(L.note.str[:60].value_counts().to_string())
