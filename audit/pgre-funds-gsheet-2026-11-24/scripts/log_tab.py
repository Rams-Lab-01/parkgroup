"""LOG tab: lines the PGRE sync added or changed recently, newest first, plus line count / net checks that must agree
between PGD Funds and PGRE FUNDS (PG Funds accounts only). Formulas only, nothing typed but the window in days.
usage: python log_tab.py <pgre|pgd> <out.json> [days, also replaces the existing LOG]   then on the VPS: python3 sheets_batch.py <sheetId> < out.json
"""
import json, sys
from pgd_ledger import PGF

SID = 777007
IDS = '{' + ','.join(map(str, PGF)) + '}'
BASE = 'DATE(2026,11,24)+TIME(11,45,0)'          # 24 Nov 07:44 UTC baseline, in Dubai time

if sys.argv[1] == 'pgd':
    syn, cols, grp = 'N', ['A', 'B', 'C', 'E', 'F', 'G', 'I', 'J', 'L', 'M'], 'LEDGER!B2:B&" · "&LEDGER!C2:C'
    cols += ['O', 'Q']                                   # Created By, Last Changed By (PGRE users)
    hdr = ['Synced (Dubai)', 'Date', 'Entity', 'PG Funds Account', 'Journal Entry', 'Partner', 'Description',
           'Inflow', 'Outflow', 'Status', 'Line ID', 'Entered by', 'Last changed by']
    amt_in, amt_out = 'LEDGER!I2:I', 'LEDGER!J2:J'
    checks = [('Ledger lines', '=COUNT(LEDGER!M2:M)'), ('Ledger net', '=SUM(LEDGER!K2:K)')]
    twin = 'Must equal PGRE FUNDS → LOG E2:E3'
else:
    syn, cols, grp = 'V', ['A', 'N', 'M', 'B', 'D', 'E', 'H', 'I', 'W', 'R'], 'LEDGER!N2:N&" · "&LEDGER!M2:M'
    hdr = ['Synced (Dubai)', 'Date', 'Company', 'Account', 'Journal Entry', 'Partner', 'Label',
           'Inflow', 'Outflow', 'Status', 'Line ID', 'In PGD Funds']
    amt_in, amt_out = 'LEDGER!H2:H', 'LEDGER!I2:I'
    pg = f'ISNUMBER(MATCH(LEDGER!K2:K,{IDS},0))'
    checks = [('PG Funds-account lines', f'=SUMPRODUCT({pg}*ISNUMBER(LEDGER!R2:R))'),
              ('PG Funds-account net', f'=SUMPRODUCT(N(+LEDGER!J2:J),{pg})')]
    twin = 'Must equal PGD Funds → LOG E2:E3'

S = f'LEDGER!{syn}2:{syn}'
win = f'ISNUMBER({S}),{S}+4/24>$B$3'
parts = [f'{S}+4/24'] + [f'LEDGER!{c}2:{c}' for c in cols]
if sys.argv[1] == 'pgre':
    parts.append(f'IF({pg},"Yes","No")')
n = len(hdr)
LIST = f'=IFERROR(SORT(FILTER({{{",".join(parts)}}},{win}),1,FALSE,11,FALSE),"Nothing synced in this window")'
SUMM = (f'=IFERROR(QUERY(FILTER({{{grp},{amt_in},{amt_out}}},{win}),"select Col1, count(Col1), sum(Col2), sum(Col3), '
        f'sum(Col2)-sum(Col3) group by Col1 order by count(Col1) desc label Col1 \'Account\', count(Col1) \'Lines\', '
        f'sum(Col2) \'Inflow\', sum(Col3) \'Outflow\', sum(Col2)-sum(Col3) \'Net\'",0),"")')

T = lambda v: {'userEnteredValue': {'formulaValue': v} if str(v).startswith('=') else
               ({'numberValue': v} if isinstance(v, (int, float)) else {'stringValue': v})}
B = lambda v: {**T(v), 'userEnteredFormat': {'textFormat': {'bold': True}}}
rows = [
    [{**T('LOG — lines the PGRE sync added or changed, newest first'), 'userEnteredFormat': {'textFormat': {'bold': True, 'fontSize': 13}}}],
    [B('Show last (days)'), {**T(int(sys.argv[3]) if len(sys.argv) > 3 else 7), 'userEnteredFormat': {'backgroundColor': {'red': 1, 'green': 0.97, 'blue': 0.8}, 'textFormat': {'bold': True}}},
     {}, B(checks[0][0]), T(checks[0][1]), {}, T(twin)],
    [B('Synced after (Dubai)'), T(f'=MAX({BASE},MAX({S})+4/24-B2)'), {}, B(checks[1][0]), T(checks[1][1])],
    [T('Status: New = dated 24 Nov or later · Back-dated = older date, posted after the 24 Nov baseline (changes past balances) · '
       'Not posted = reset or cancelled in PGRE (amount zeroed) · blank = an older line edited in PGRE')],
    [B(h) for h in hdr],
    [T(LIST)],
]
summ_hdr = [{'userEnteredValue': {'stringValue': 'By account in this window'}, 'userEnteredFormat': {'textFormat': {'bold': True}}}]

navy = {'backgroundColor': {'red': 0x20 / 255, 'green': 0x30 / 255, 'blue': 0x68 / 255},
        'textFormat': {'bold': True, 'foregroundColor': {'red': 1, 'green': 1, 'blue': 1}}, 'wrapStrategy': 'WRAP'}
rng = lambda r0, r1, c0, c1: {'sheetId': SID, 'startRowIndex': r0, 'endRowIndex': r1, 'startColumnIndex': c0, 'endColumnIndex': c1}
fmt = lambda r, f, fields: {'repeatCell': {'range': r, 'cell': {'userEnteredFormat': f}, 'fields': fields}}
num = '#,##0.00;[Red](#,##0.00);"-"'
cf = lambda formula, f: {'addConditionalFormatRule': {'index': 0, 'rule': {'ranges': [rng(5, 5000, 0, n)],
                         'booleanRule': {'condition': {'type': 'CUSTOM_FORMULA', 'values': [{'userEnteredValue': formula}]}, 'format': f}}}}
SC = n + 1                                           # summary block starts one blank column after the list
widths = [130, 95, 110 if n == 12 else 60, 190, 170, 190, 260, 105, 105, 85, 75] + ([80] if n == 12 else [120, 120])

reqs = [{'deleteSheet': {'sheetId': SID}}] if len(sys.argv) > 3 else []
reqs += [
    {'addSheet': {'properties': {'sheetId': SID, 'title': 'LOG', 'index': 1, 'gridProperties': {'frozenRowCount': 5},
                                 'tabColorStyle': {'rgbColor': {'red': 0x38 / 255, 'green': 0xBD / 255, 'blue': 0xF8 / 255}}}}},
    {'updateCells': {'start': {'sheetId': SID, 'rowIndex': 0, 'columnIndex': 0}, 'rows': [{'values': r} for r in rows],
                     'fields': 'userEnteredValue,userEnteredFormat'}},
    {'updateCells': {'start': {'sheetId': SID, 'rowIndex': 3, 'columnIndex': SC}, 'rows': [{'values': summ_hdr}, {'values': [T(SUMM)]}],
                     'fields': 'userEnteredValue,userEnteredFormat'}},
    fmt(rng(4, 5, 0, n), navy, 'userEnteredFormat(backgroundColor,textFormat,wrapStrategy)'),
    fmt(rng(4, 5, SC, SC + 5), navy, 'userEnteredFormat(backgroundColor,textFormat,wrapStrategy)'),
    fmt(rng(2, 3, 1, 2), {'numberFormat': {'type': 'DATE_TIME', 'pattern': 'dd-mmm-yyyy hh:mm'}}, 'userEnteredFormat.numberFormat'),
    fmt(rng(1, 2, 4, 5), {'numberFormat': {'type': 'NUMBER', 'pattern': '#,##0'}, 'textFormat': {'bold': True}}, 'userEnteredFormat(numberFormat,textFormat)'),
    fmt(rng(2, 3, 4, 5), {'numberFormat': {'type': 'NUMBER', 'pattern': num}, 'textFormat': {'bold': True}}, 'userEnteredFormat(numberFormat,textFormat)'),
    fmt(rng(1, 2, 6, 7), {'textFormat': {'italic': True, 'foregroundColor': {'red': .4, 'green': .45, 'blue': .55}}}, 'userEnteredFormat.textFormat'),
    fmt(rng(3, 4, 0, 1), {'textFormat': {'italic': True, 'fontSize': 9, 'foregroundColor': {'red': .4, 'green': .45, 'blue': .55}}, 'wrapStrategy': 'OVERFLOW_CELL'},
        'userEnteredFormat(textFormat,wrapStrategy)'),
    fmt(rng(5, 5000, 0, 1), {'numberFormat': {'type': 'DATE_TIME', 'pattern': 'dd-mmm hh:mm'}}, 'userEnteredFormat.numberFormat'),
    fmt(rng(5, 5000, 1, 2), {'numberFormat': {'type': 'DATE', 'pattern': 'dd-mmm-yyyy'}}, 'userEnteredFormat.numberFormat'),
    fmt(rng(5, 5000, 7, 9), {'numberFormat': {'type': 'NUMBER', 'pattern': num}}, 'userEnteredFormat.numberFormat'),
    fmt(rng(5, 500, SC + 1, SC + 2), {'numberFormat': {'type': 'NUMBER', 'pattern': '#,##0'}}, 'userEnteredFormat.numberFormat'),
    fmt(rng(5, 500, SC + 2, SC + 5), {'numberFormat': {'type': 'NUMBER', 'pattern': num}}, 'userEnteredFormat.numberFormat'),
    {'setBasicFilter': {'filter': {'range': rng(4, 5000, 0, n)}}},
    cf('=$J6="Back-dated"', {'backgroundColor': {'red': 0xFE / 255, 'green': 0xF3 / 255, 'blue': 0xC7 / 255}}),
    cf('=$J6="New"', {'backgroundColor': {'red': 0xE0 / 255, 'green': 0xF2 / 255, 'blue': 0xFE / 255}}),
    cf('=$J6="Not posted"', {'textFormat': {'italic': True, 'foregroundColor': {'red': .6, 'green': .64, 'blue': .7}}}),
    {'updateDimensionProperties': {'range': {'sheetId': SID, 'dimension': 'ROWS', 'startIndex': 4, 'endIndex': 5},
                                   'properties': {'pixelSize': 34}, 'fields': 'pixelSize'}},
]
for i, w in enumerate(widths + [20] * (SC - len(widths)) + [210, 60, 115, 115, 115]):
    reqs.append({'updateDimensionProperties': {'range': {'sheetId': SID, 'dimension': 'COLUMNS', 'startIndex': i, 'endIndex': i + 1},
                                               'properties': {'pixelSize': w}, 'fields': 'pixelSize'}})
json.dump({'requests': reqs}, open(sys.argv[2], 'w'))
print('requests', len(reqs))
