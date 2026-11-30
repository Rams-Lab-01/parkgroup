"""TEAM-v3 = TEAM-v2 + the 19-Nov recheck (v3_changes.pkl). v2 is not touched. Formulas stay; only Action (G), Confidence (H),
Impact (X) and the review note (AL) of the listed rows change, each row checked by its ID before writing."""
import pandas as pd, openpyxl
from openpyxl.styles import Font, PatternFill
E = r'C:\Parkgroup Data\audit\bank-recon-recheck-2026-11-19\evidence'
SRC = r'C:\Parkgroup Data\reports\PGD-Reconciliation-Correction-Register-LIVE-18Nov2026-TEAM-v2.xlsx'
DST = r'C:\Parkgroup Data\reports\PGD-Reconciliation-Correction-Register-LIVE-19Nov2026-TEAM-v3.xlsx'
C = pd.read_pickle(E + r'\v3_changes.pkl')
wb = openpyxl.load_workbook(SRC); ws = wb['REGISTER']
row_of = {ws.cell(r, 1).value: r for r in range(5, ws.max_row + 1) if ws.cell(r, 1).value}
ORANGE = PatternFill('solid', fgColor='FCE4D6'); n = 0
for c in C.itertuples():
    r = row_of[c.ID]; assert ws.cell(r, 3).value == c.Account and ws.cell(r, 7).value == c.old_action, c.ID
    if c.new_action:
        ws.cell(r, 7).value = c.new_action; ws.cell(r, 24).value = c.new_impact
        for col in (7, 24): ws.cell(r, col).fill = ORANGE
    if c.new_conf: ws.cell(r, 8).value = c.new_conf; ws.cell(r, 8).fill = ORANGE
    old = ws.cell(r, 38).value; ws.cell(r, 38).value = c.note + (f' | 18-Nov: {old}' if old else ''); n += 1
# change log tab
lg = wb.create_sheet('RECHECK 19-NOV', 1)
lg['A1'] = 'RECHECK 19-NOV-2026 - what changed in this version (v3) and why'; lg['A1'].font = Font(bold=True, size=14)
lg['A2'] = ('Checked against the bank sheets of PGD-Funds.xlsx (19-Nov 13:51) and PGRE read live 19-Nov (read-only). Orange cells in REGISTER are changed. '
            'A row is only changed together with the other register rows on the same bank line, and only when those rows net to <= AED 1.00, '
            'so every account still lands on the bank statement. Current reconciliation per bank: PGD-Bank-Reconciliation-Statements-19Nov2026.xlsx.')
lg['A2'].alignment = openpyxl.styles.Alignment(wrap_text=True); lg.merge_cells('A2:I2'); lg.row_dimensions[2].height = 60
S = C.assign(change=C.new_action.fillna(C.new_conf.map(lambda v: f'confidence -> {v}' if isinstance(v, str) else None)).fillna('note only'))
summ = S.groupby(['old_action', 'change']).agg(rows=('ID', 'size'), impact_before=('old_impact', 'sum')).round(2).reset_index()
hdr = ['Register action (18-Nov)', 'Change in v3', 'Rows', 'Impact before (AED)']
for i, h in enumerate(hdr, 1): lg.cell(5, i, h).font = Font(bold=True)
for j, rr in enumerate(summ.itertuples(index=False), 6):
    for i, v in enumerate(rr, 1): lg.cell(j, i, v)
k = 7 + len(summ)
cols = ['ID', 'Account', 'Action 18-Nov', 'Action v3', 'Confidence v3', 'Impact 18-Nov', 'Impact v3', 'Why (proof)']
for i, h in enumerate(cols, 1): lg.cell(k, i, h).font = Font(bold=True)
for j, c in enumerate(C.sort_values(['new_action', 'ID'], na_position='last').itertuples(), k + 1):
    for i, v in enumerate([c.ID, c.Account, c.old_action, c.new_action or c.old_action, c.new_conf or c.old_conf, c.old_impact,
                           c.old_impact if pd.isna(c.new_impact) else c.new_impact, c.note], 1): lg.cell(j, i, v)
for col, w in zip('ABCDEFGH', [14, 40, 16, 22, 16, 16, 14, 140]): lg.column_dimensions[col].width = w
# START HERE: version line at the top
sh = wb['START HERE']
for m in list(sh.merged_cells.ranges): sh.unmerge_cells(str(m))      # insert_rows does not move merges: v2 had A2:B2 only
sh.insert_rows(2)
sh['A2'] = ('VERSION v3 (19-Nov-2026): ' + f'{int(C.new_action.notna().sum())} rows changed to NO ENTRY - SUPPORTED (real bank money the 18-Nov version wanted to cancel, '
            'and the RECORD rows that would have booked the same bank line a second time); see tab RECHECK 19-NOV. Bank cut-off of this register is unchanged - '
            'for the reconciliation on the 19-Nov statements use PGD-Bank-Reconciliation-Statements-19Nov2026.xlsx.')
sh['A2'].font = Font(bold=True, color='C00000'); sh['A2'].alignment = openpyxl.styles.Alignment(wrap_text=True); sh.row_dimensions[2].height = 75
sh.merge_cells('A2:B2'); sh.merge_cells('A3:B3')
lg_note = ('Owner rule 19-Nov: bank charges, fees and retention are booked at month end as the required entries, each by its correct category - a month-end entry that equals the bank lines of the month is correct, '
           'so the 18-Nov rows that cancelled it and re-recorded the lines one by one are set to NO ENTRY. VAT: none in 2024 (not registered); from 2025 the VAT on '
           'bank charges must go to VAT Input - see sheet VAT ON BANK CHARGES in PGD-Bank-Reconciliation-Statements-19Nov2026.xlsx.')
lg['A3'] = lg_note; lg['A3'].alignment = openpyxl.styles.Alignment(wrap_text=True); lg.merge_cells('A3:I3'); lg.row_dimensions[3].height = 60
wb.save(DST); print('rows written', n, '->', DST)
