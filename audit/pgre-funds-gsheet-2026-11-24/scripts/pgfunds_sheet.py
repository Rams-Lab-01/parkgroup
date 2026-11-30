"""Build the Sheets batchUpdate that adds 'PG FUNDS vs PGRE' and points the DASHBOARD at PG Funds balances.

Owner 24 Nov: balances follow PG Funds (PGRE GL is not reconciled yet); PGRE only for the difference.
Reported balance = PG Funds balance at the cut-off (typed input) + PGRE lines dated after the cut-off (live LEDGER).
usage: python pgfunds_sheet.py <pgre.pkl> <out.json>
"""
import sys, json, pandas as pd

A, L = pd.read_pickle(sys.argv[1])
ENTITY = {1: 'PH', 2: 'PGI', 3: 'PBR1', 4: 'PBR2', 5: 'AIWA', 6: 'PRY', 7: 'PGS'}
ORDER = ['PBR1', 'PBR2', 'PRY', 'PH', 'PGI', 'PGS', 'AIWA']
CATS = ['Bank', 'Escrow', 'Retention', 'Cash', 'Cards & Wallets', 'Other (PDC / Intercompany)']


def category(n):
    n = n.lower()
    for k, c in (('escrow', 'Escrow'), ('retention', 'Retention'), ('payable', CATS[5]), ('pdc', CATS[5]), ('alaan', CATS[4]),
                 ('amex', CATS[4]), ('noqodi', CATS[4]), ('merchant', CATS[4]), ('cash', 'Cash'), ('decca', 'Cash')):
        if k in n:
            return c
    return 'Bank'


# same row order as ACCOUNTS (build.py)
A = A.assign(entity=A.company_id.map(ENTITY), cat=A.account.map(category))
A['o'] = A.entity.map(ORDER.index) * 100 + A.cat.map(CATS.index)
A = A.sort_values(['o', 'code', 'account_id']).reset_index(drop=True)

# PG Funds balance at cut-off: PGD-Funds (3).xlsx FUNDS POSITION 24112026 1100HRS, else the sheet's own totals row
from pgd_ledger import FP, PGF_BAL as PGF   # PG Funds balances at upload, shared with nov_items.py

SID, DB = 777001, 1885912721
SH = "'PG FUNDS vs PGRE'"
fv = lambda f: {'userEnteredValue': {'formulaValue': f}}
sv = lambda s: {'userEnteredValue': {'stringValue': s}}
nv = lambda x: {'userEnteredValue': {'numberValue': x}}
rgb = lambda h: {'red': int(h[0:2], 16) / 255, 'green': int(h[2:4], 16) / 255, 'blue': int(h[4:6], 16) / 255}
G = lambda r0, r1, c0, c1, sid=SID: {'sheetId': sid, 'startRowIndex': r0, 'endRowIndex': r1, 'startColumnIndex': c0, 'endColumnIndex': c1}
fmt = lambda rng, f, fields: {'repeatCell': {'range': rng, 'cell': {'userEnteredFormat': f}, 'fields': ','.join('userEnteredFormat.' + k for k in f)}}
cell = lambda sid, r, c, rows: {'updateCells': {'start': {'sheetId': sid, 'rowIndex': r, 'columnIndex': c}, 'rows': rows, 'fields': 'userEnteredValue'}}

hdr = ['Entity', 'Category', 'Account (PGRE)', 'Account ID', 'PG Funds sheet', 'PG Funds balance at cut-off',
       'PGRE movements after cut-off', 'Reported balance (PG Funds + new PGRE)', 'PGRE GL balance (live)',
       'Difference (Reported - PGRE)', 'Status', 'Last PGRE entry', 'PG Funds source']
rows = [{'values': [sv('PG FUNDS vs PGRE - balances follow PG Funds; PGRE shown for reconciliation only')]},
        {'values': [sv('PG Funds balances as at (cut-off)'), {}, fv('=DATE(2026,11,24)'), {},
                    sv('Source: PGD-Funds (3).xlsx, FUNDS POSITION 24112026 1100HRS. Blue cells are inputs: refresh them from PG Funds and move the cut-off date with them.')]},
        {'values': []},
        {'values': [sv(h) for h in hdr]}]
# row 5 holds the formulas (all row-relative); copyPaste fills them down, then F (PG Funds) and M (source) get values
rows.append({'values': [
    fv('=ACCOUNTS!E4'), fv('=ACCOUNTS!F4'), fv('=ACCOUNTS!C4'), fv('=ACCOUNTS!A4'), fv('=ACCOUNTS!J4'), {},
    fv('=SUMIFS(LEDGER!$J:$J,LEDGER!$K:$K,$D5,LEDGER!$A:$A,">"&$C$2)'), fv('=IF(F5="","",F5+G5)'),
    fv('=SUMIFS(LEDGER!$J:$J,LEDGER!$K:$K,$D5)'), fv('=IF(H5="","",H5-I5)'),
    fv('=IF(F5="","Not in PG Funds",IF(ABS(J5)<0.005,"Agrees","Differs"))'), fv('=ACCOUNTS!Q5'.replace('Q5', 'Q4'))]})
pgcol = [{'values': [nv(PGF[a]) if a in PGF else {}]} for a in A.account_id]
srccol = [{'values': [sv('FUNDS POSITION' if a in FP else ('sheet totals row' if a in PGF else ''))]} for a in A.account_id]
T = 5 + len(A)        # total row (1-based)
rows.append({'values': [sv('TOTAL (accounts in PG Funds)'), {}, {}, {}, {}, fv(f'=SUM(F5:F{T-1})'), fv(f'=SUMIFS(G5:G{T-1},F5:F{T-1},"<>")'),
                        fv(f'=SUM(H5:H{T-1})'), fv(f'=SUMIFS(I5:I{T-1},F5:F{T-1},"<>")'), fv(f'=H{T}-I{T}'),
                        fv(f'=COUNTIF(K5:K{T-1},"Differs")&" differ"')]})
rows.append({'values': [sv('PGRE accounts not in PG Funds'), {}, {}, {}, {}, {}, {}, {}, fv(f'=SUMIFS(I5:I{T-1},F5:F{T-1},"")'), {},
                        fv(f'=COUNTIF(K5:K{T-1},"Not in PG Funds")&" accounts"')]})

NUM = {'numberFormat': {'type': 'NUMBER', 'pattern': '#,##0.00;[Red](#,##0.00);"-"'}}
req = [
    {'addSheet': {'properties': {'sheetId': SID, 'title': 'PG FUNDS vs PGRE', 'index': 1,
                                 'gridProperties': {'rowCount': T + 5, 'columnCount': 13, 'frozenRowCount': 4}}}},
    cell(SID, 0, 0, rows),
    {'copyPaste': {'source': G(4, 5, 0, 12), 'destination': G(5, T - 1, 0, 12), 'pasteType': 'PASTE_FORMULA'}},
    cell(SID, 4, 5, pgcol), cell(SID, 4, 12, srccol),
    fmt(G(0, 1, 0, 1), {'textFormat': {'bold': True, 'fontSize': 14, 'foregroundColorStyle': {'rgbColor': rgb('203068')}}}, 'userEnteredFormat.textFormat'),
    fmt(G(3, 4, 0, 13), {'backgroundColorStyle': {'rgbColor': rgb('203068')}, 'wrapStrategy': 'WRAP',
                         'textFormat': {'bold': True, 'foregroundColorStyle': {'rgbColor': rgb('FFFFFF')}}},
        'userEnteredFormat(backgroundColorStyle,textFormat,wrapStrategy)'),
    fmt(G(4, T + 1, 5, 10), NUM, 'userEnteredFormat.numberFormat'),
    fmt(G(4, T - 1, 11, 12), {'numberFormat': {'type': 'DATE', 'pattern': 'dd-mmm-yyyy'}}, 'userEnteredFormat.numberFormat'),
    fmt(G(1, 2, 2, 3), {'numberFormat': {'type': 'DATE', 'pattern': 'dd-mmm-yyyy'}, 'backgroundColorStyle': {'rgbColor': rgb('38BDF8')},
                        'textFormat': {'bold': True}}, 'userEnteredFormat(numberFormat,backgroundColorStyle,textFormat)'),
    fmt(G(4, T - 1, 5, 6), {'backgroundColorStyle': {'rgbColor': rgb('E0F2FE')}}, 'userEnteredFormat.backgroundColorStyle'),
    fmt(G(T - 1, T + 1, 0, 13), {'textFormat': {'bold': True}, 'backgroundColorStyle': {'rgbColor': rgb('F2F4F8')}},
        'userEnteredFormat(textFormat,backgroundColorStyle)'),
    {'addConditionalFormatRule': {'index': 0, 'rule': {'ranges': [G(4, T - 1, 9, 11)], 'booleanRule': {
        'condition': {'type': 'CUSTOM_FORMULA', 'values': [{'userEnteredValue': '=$K5="Differs"'}]},
        'format': {'textFormat': {'bold': True, 'foregroundColorStyle': {'rgbColor': rgb('B42318')}}}}}}},
    {'addConditionalFormatRule': {'index': 1, 'rule': {'ranges': [G(4, T - 1, 10, 11)], 'booleanRule': {
        'condition': {'type': 'TEXT_EQ', 'values': [{'userEnteredValue': 'Agrees'}]},
        'format': {'textFormat': {'foregroundColorStyle': {'rgbColor': rgb('067647')}}}}}}},
    {'updateDimensionProperties': {'range': {'sheetId': SID, 'dimension': 'COLUMNS', 'startIndex': 0, 'endIndex': 13},
                                   'properties': {'pixelSize': 135}, 'fields': 'pixelSize'}},
    {'updateDimensionProperties': {'range': {'sheetId': SID, 'dimension': 'COLUMNS', 'startIndex': 2, 'endIndex': 3},
                                   'properties': {'pixelSize': 230}, 'fields': 'pixelSize'}},
    {'updateDimensionProperties': {'range': {'sheetId': SID, 'dimension': 'COLUMNS', 'startIndex': 12, 'endIndex': 13},
                                   'properties': {'pixelSize': 200}, 'fields': 'pixelSize'}},
]

# DASHBOARD: tiles, entity matrix and escrow block now read the Reported balance
Hc, Ac, Bc = (f'{SH}!${c}$5:${c}${T-1}' for c in 'HAB')
tiles = [f'=SUMIFS({Hc},{Bc},"<>{CATS[5]}")'] + [f'=SUMIFS({Hc},{Bc},"{c}")' for c in CATS[:5]]
req += [cell(DB, 6, 2 * k, [{'values': [fv(f)]}]) for k, f in enumerate(tiles)]
req.append(cell(DB, 7, 0, [{'values': [sv('Balances follow PG Funds at the cut-off plus PGRE entries dated after it (sheet PG FUNDS vs PGRE). Excludes Other (PDC / Intercompany). AED.')]}]))
req.append(cell(DB, 9, 0, [{'values': [sv('BY ENTITY (reported balance: PG Funds + PGRE after cut-off)')]}]))
req.append(cell(DB, 11, 1, [{'values': [fv(f'=SUMIFS({Hc},{Ac},$A{12 + i},{Bc},"{c}")') for c in CATS]} for i in range(7)]))
req.append(cell(DB, 11, 10, [{'values': [fv(f'=SUMIFS({Hc},{Ac},"{e}",{Bc},"Escrow")'), fv(f'=SUMIFS({Hc},{Ac},"{e}",{Bc},"Retention")')]}
                              for e in ('PBR1', 'PBR2', 'PRY')]))
# FUNDS POSITION E21 "Funds Available/Short" = its operating lines E11:E20 (PGI_MSHQ_OPS+CAP = PGRE 2375)
E21 = '{4641,4642,4259,6510,6504,717,2375,2165,2206}'
req.append(cell(SID, T + 1, 0, [{'values': [sv('FUNDS AVAILABLE / SHORT (= PG Funds FUNDS POSITION E21)'), {}, {}, {}, {}] +
                                [fv(f'=SUMPRODUCT(N(+{c}5:{c}{T-1}),ISNUMBER(MATCH($D5:$D{T-1},{E21},0)))') for c in 'FGHI'] +
                                [fv(f'=H{T+2}-I{T+2}')]}]))
req.append({'copyPaste': {'source': G(5, 7, 10, 11, DB), 'destination': G(5, 7, 12, 13, DB), 'pasteType': 'PASTE_FORMAT'}})
req.append(cell(DB, 5, 12, [{'values': [sv('FUNDS AVAILABLE / SHORT')]}, {'values': [fv(f"={SH}!H{T+2}")]}]))
req.append(cell(DB, 27, 0,[{'values': [sv('PGRE MOVEMENTS BY ACCOUNT (period From - To, PGRE GL, for reconciliation)')]}]))
json.dump(req, open(sys.argv[2], 'w'), separators=(',', ':'))
print(len(req), 'requests', len(json.dumps(req)), 'chars; total row', T, '; accounts with PG Funds balance', sum(a in PGF for a in A.account_id))
