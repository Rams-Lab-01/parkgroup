"""COMMITMENTS + FORECAST for the PGRE FUNDS Google Sheet, plus forecast columns on FUNDS POSITION and an account
directory on the DASHBOARD.

Follows PG Funds (owner 24 Nov): Commitments are typed by hand, everything derived is a formula.
 - COMMITMENTS: PG Funds 'Commitments' columns A-AD, seeded with the open rows of the PG Funds file; derived
   columns are one ARRAYFORMULA in the header row so new rows calculate themselves. AE 'In 30-day cycle' (tick box)
   replaces the hand-typed S/No list on PG Funds FUNDS POSITION T26:T130 (seeded from it); AF = still to pay/receive.
 - FUNDS POSITION M:Y: PG Funds F:R (Customer Advances, Overdue, Internal Movement, Net, Receipts/Due/Net 7-15-30d),
   SUMIFS over ticked open rows by 'Pay from'. Customer Advances / Internal Movement are typed (seeded from PG Funds).
 - FORECAST: the PG Funds pivots rebuilt as formulas (30 days by bank / by project, by project by month, escrow).
usage: python commitments_build.py <PGD-Funds.xlsx> <out.json> [--rebuild]
"""
import sys, json, datetime as dt
from openpyxl import load_workbook

SRC, OUT = sys.argv[1], sys.argv[2]
REBUILD = sys.argv[3:] == ['--rebuild']   # sheets already exist: drop + recreate COMMITMENTS/FORECAST, FP already widened
DASH, FP, COM, FC = 1885912721, 777002, 777004, 777005
TABS = [('PBR1-UBL', 1084149241), ('PBR1-FAB', 1017502016), ('PBR1-Escrow-RAK', 2026616296), ('PBR1-Retention-RAK', 1578733807),
        ('Cash AJ (PBR1)', 1044558755), ('Cash-Deca-PBR1', 1371062165), ('Merchant Account', 1062678836), ('PBR2-MSHQ', 613592217),
        ('PBR2-Escrow-MSHQ', 607251247), ('PBR2-Retention-MSHQ', 1711665337), ('Cash-Deca-PBR2', 230784385), ('IC3-UBL-PBR1', 457171554),
        ('PRY-UBL (IC3)', 871488884), ('PRY-UBL (IC3) Escrow', 24893693), ('PRY-UBL (IC3) Retention', 1527035677),
        ('AlaanCard-PRY', 1102293723), ('Noqoodi', 144696308), ('PH-MSHQ', 250013558), ('PH-UBL', 1611155805),
        ('AlaanCard-PH', 2108976980), ('PGI_MSHQ (PGI)', 80908979), ('Cash Account', 1222257804), ('Cash in Hand (PGI)', 825776174),
        ('Cash AJ', 476630227), ('AlaanCard-PGI', 1616340284), ('PGI_MSHQ_USD', 1563787354), ('PGI_MSHQ_PGS', 1711927206),
        ('CASH_PGS_HO', 1232199164), ('CASH_PGS_GT', 1625404001), ('AlaanCard-PGS', 443691129)]
WORK = [('FUNDS POSITION', FP, 'Funds Available + 7/15/30-day forecast'), ('COMMITMENTS', COM, 'Payments due - type new ones here'),
        ('FORECAST', FC, 'All open commitments by bank, project, month'), ('ITEMS', 777003, 'Open reconciling items PG Funds vs PGRE'),
        ('PG FUNDS vs PGRE', 777001, 'Balance per account, PG Funds vs PGRE'), ('STATEMENT', 1626518643, 'Pick any account in C3'),
        ('LEDGER', 71105682, 'Every synced PGRE line'), ('HOW IT WORKS', 950832402, 'How the sheet is fed')]
GID = dict(TABS) | {t: g for t, g, _ in WORK}
FP_ROWS = {13: 'PBR1-UBL', 14: 'PBR1-FAB', 15: 'PBR2-MSHQ', 16: 'PRY-UBL (IC3)', 17: 'PH-UBL', 18: 'Cash Account',
           19: 'PGI_MSHQ_PGS', 20: 'PGI_MSHQ_PGS', 21: 'PGI_MSHQ_USD', 22: 'CASH_PGS_HO'}   # FUNDS POSITION row -> statement tab
STATUS = ['Unpaid', 'Chq Issued', 'Chq Printed', 'Chq Signed', 'Hold', 'Chq on Hold', 'Receivable', 'Paid', 'Received',
          'Intercompany', 'Cheque Cancelled', 'Not Payable', 'Chq Issued - Security CHQ']
CLOSED = ['Paid', 'Received', 'Intercompany', 'Cheque Cancelled', 'Not Payable', 'Chq Issued - Security CHQ']
STATUS_FIX = {s.lower(): s for s in STATUS} | {'cheque on hold': 'Chq on Hold', 'recevable': 'Receivable'}
PAYFROM_FIX = {'PGI-MSHQ': 'PGI_MSHQ_OPS', 'PGI+MSHQ_OPS': 'PGI_MSHQ_OPS', 'PH-UBL': 'PH_UBL'}
PROJECT_FIX = {'PGI': '1. PGI', 'PH': '6. PH', 'Cove': 'COVE'}
PAYFROM = ['PBR1_UBL', 'PBR1_FAB', 'PBR2_MSHQ', 'PRY_UBL', 'PH_UBL', 'Cash Account', 'PGI_MSHQ_OPS', 'PGI_MSHQ_CAP', 'PGI_MSHQ_USD',
           'Cash_PGS_HO', 'Cash_PGS_GT', 'PBR1_RAK_ESCROW', 'PBR2_MSHQ_ESCROW', 'PRY_UBL_ESCROW', 'PH-MSHQ', 'PBR1-Cash-DECA',
           'PBR2-Cash-DECA', 'Alaan', 'Noqoodi']
HEAD = ['S. No.', 'Project', 'Chq / Due date', 'Main Group', 'Payment to', 'Detailed Description', 'Amount AED', 'Pay from',
        'Payment Status', None, None, None, 'Pay date', 'Short Remark', None, 'Cheque No.', 'GL Name', 'Entry Date', None,
        'Payment Mode', None, 'Payment source', 'Invoice/Ref No.', 'Nature', 'Amount before Vat', 'VAT', None,
        'Actual chq date', 'ERP Status', 'Remarks', 'In 30-day cycle', None, 'Planned pay date', None]
NCOL, R0 = len(HEAD), 5          # header on row 4, data from row 5
G = lambda c: f'COMMITMENTS!${c}$5:${c}'
CLOSED_ARR = '{' + ';'.join(f'"{s}"' for s in CLOSED) + '}'
D = 'TODAY()'
ARRAY = {   # col index -> header-row formula (blank when the row has no Amount)
    9: f'={{"Due Month";ARRAYFORMULA(IF(G5:G="","",IF(I5:I="Paid","Paid",IF(C5:C="","",IF(C5:C<={D},"Over Due",TEXT(C5:C,"yyyy-mm"))))))}}',
    10: '={"Pay Month";ARRAYFORMULA(IF(M5:M="","",TEXT(M5:M,"yyyy-mm")))}',
    11: '={"Pay Year";ARRAYFORMULA(IF(M5:M="","",TEXT(M5:M,"yyyy")))}',
    14: '={"Remark for Reporting";ARRAYFORMULA(IF(E5:E&N5:N="","",E5:E&" - "&N5:N))}',
    18: '={"inflow/outflow";ARRAYFORMULA(IF(G5:G="","",IF(G5:G<0,"Inflow",IF(G5:G>0,"Outflow",""))))}',
    20: ('={"Ageing";ARRAYFORMULA(IF(G5:G="","",IF(AF5:AF=FALSE,"-",IF(C5:C="","9. No due date",IF(C5:C<TODAY(),"1. Overdue",'
         'IF(C5:C=TODAY(),"2. Due Today",IF(C5:C<=TODAY()+7,"3. Due in 7 Days",IF(C5:C<=TODAY()+15,"4. Due in 15 Days",'
         'IF(C5:C<=TODAY()+30,"5. Due in 30 Days",IF(C5:C<=TODAY()+60,"6. Due in 60 Days",IF(C5:C<=TODAY()+90,"7. Due in 90 Days",'
         '"8. Over 90 Days")))))))))))}'),
    26: '={"Due Days";ARRAYFORMULA(IF((G5:G="")+(C5:C=""),"",IF(M5:M<>"","Cleared",IFERROR(TODAY()-C5:C,""))))}',
    33: '={"Forecast date";ARRAYFORMULA(IF(G5:G="","",IF(AG5:AG<>"",AG5:AG,IF(ISNUMBER(C5:C),C5:C,""))))}',
    31: f'={{"Counts in forecast";ARRAYFORMULA(IF(G5:G="","",ISNA(MATCH(TRIM(I5:I),{CLOSED_ARR},0))))}}',
}
DATE_COLS, AMT_COLS = (2, 12, 17, 27, 32, 33), (6, 24, 25)

NAVY, PANEL, GREY, WHITE = (0x20, 0x30, 0x68), (0xF2, 0xF4, 0xF8), (0xE5, 0xE7, 0xEB), (0xFF, 0xFF, 0xFF)
rgb = lambda c: {'red': c[0] / 255, 'green': c[1] / 255, 'blue': c[2] / 255}
NUM = {'numberFormat': {'type': 'NUMBER', 'pattern': '#,##0.00;(#,##0.00);"-"'}}
DATE = {'numberFormat': {'type': 'DATE', 'pattern': 'dd-mmm-yyyy'}}


def rng(sid, r1, c1, r2, c2):   # 1-based inclusive
    return {'sheetId': sid, 'startRowIndex': r1 - 1, 'endRowIndex': r2, 'startColumnIndex': c1 - 1, 'endColumnIndex': c2}


def cell(v):
    if v is None or v == '':
        return {}
    if isinstance(v, bool):
        return {'userEnteredValue': {'boolValue': v}}
    if isinstance(v, (int, float)):
        return {'userEnteredValue': {'numberValue': v}}
    if isinstance(v, str) and v.startswith('='):
        return {'userEnteredValue': {'formulaValue': v}}
    return {'userEnteredValue': {'stringValue': str(v)}}


def put(sid, r, c, rows):
    return {'updateCells': {'start': {'sheetId': sid, 'rowIndex': r - 1, 'columnIndex': c - 1},
                            'rows': [{'values': [cell(v) for v in row]} for row in rows], 'fields': 'userEnteredValue'}}


def fmt(sid, r1, c1, r2, c2, f, fields):
    return {'repeatCell': {'range': rng(sid, r1, c1, r2, c2), 'cell': {'userEnteredFormat': f}, 'fields': fields}}


def header(sid, r1, c1, r2, c2):
    return fmt(sid, r1, c1, r2, c2, {'backgroundColor': rgb(NAVY), 'wrapStrategy': 'WRAP', 'verticalAlignment': 'MIDDLE',
                                     'textFormat': {'bold': True, 'foregroundColor': rgb(WHITE)}},
               'userEnteredFormat.backgroundColor,userEnteredFormat.wrapStrategy,userEnteredFormat.verticalAlignment,'
               'userEnteredFormat.textFormat')


def bold(sid, r1, c1, r2, c2, size=10, color=NAVY):
    return fmt(sid, r1, c1, r2, c2, {'textFormat': {'bold': True, 'fontSize': size, 'foregroundColor': rgb(color)}},
               'userEnteredFormat.textFormat')


def num(sid, r1, c1, r2, c2):
    return fmt(sid, r1, c1, r2, c2, NUM, 'userEnteredFormat.numberFormat')


def shade(sid, r1, c1, r2, c2, c=PANEL):
    return fmt(sid, r1, c1, r2, c2, {'backgroundColor': rgb(c)}, 'userEnteredFormat.backgroundColor')


def widths(sid, ws, start=0):
    return [{'updateDimensionProperties': {'range': {'sheetId': sid, 'dimension': 'COLUMNS', 'startIndex': start + i,
                                                     'endIndex': start + i + 1},
                                           'properties': {'pixelSize': w}, 'fields': 'pixelSize'}} for i, w in enumerate(ws)]


def serial(v):
    return (v - dt.datetime(1899, 12, 30)).days if isinstance(v, dt.datetime) else v


# ---------------------------------------------------------------- source: PG Funds file
wb = load_workbook(SRC, read_only=True, data_only=True)
fpv = list(wb['FUNDS POSITION'].iter_rows(min_row=11, max_row=130, max_col=34, values_only=True))
cycle = {int(r[19]) for r in fpv[15:] if isinstance(r[19], (int, float))}
adv = {r[1]: (r[5] or 0, r[7] or 0) for r in fpv[:10]}              # PG Funds F (Customer Advances), H (Internal Movement)
# PG Funds treasury moved some overdue cycle rows into a later window by typing the amount there (S/No 1440 etc.):
# keep that as a Planned pay date = end of the window they chose (as at the file date), with a note.
T0 = dt.datetime(2026, 11, 24)
WIN = {30: (0, None), 31: (7, 'Due in 7 Days'), 32: (15, 'Due in 15 Days'), 33: (30, 'Due in 30 Days')}
due = {int(r[0]): r[2] for r in wb['Commitments'].iter_rows(min_row=2, max_col=3, values_only=True) if isinstance(r[0], (int, float))}
plan = {}
for r in fpv[15:]:
    if not isinstance(r[19], (int, float)):
        continue
    typed = next((j for j in (30, 31, 32, 33) if isinstance(r[j], (int, float)) and r[j]), None)
    c = due.get(int(r[19]))
    if typed is None or not isinstance(c, dt.datetime):
        continue
    k = (c - T0).days
    natural = 30 if k <= 0 else 31 if k <= 7 else 32 if k <= 15 else 33 if k <= 30 else None
    if natural != typed:
        days, label = WIN[typed]
        plan[int(r[19])] = (serial(T0 + dt.timedelta(days=days)),
                            f'Set from PG Funds 24-Nov-2026: due {c:%d-%b-%Y}, treasury listed it under '
                            f'"{label or "Overdue"}". Change or clear as needed.')
print('planned pay dates from PG Funds:', len(plan))
seed = []
for r in wb['Commitments'].iter_rows(min_row=2, max_col=30, values_only=True):
    if r[6] in (None, '') or str(r[8] or '').strip().lower() in ('paid', 'received', 'intercompany'):
        continue
    r = [x.strip() if isinstance(x, str) else x for x in r]
    r[1] = PROJECT_FIX.get(r[1], r[1])
    r[7] = PAYFROM_FIX.get(r[7], r[7])
    r[8] = STATUS_FIX.get(str(r[8]).lower(), r[8])
    row = [serial(v) if i in DATE_COLS else v for i, v in enumerate(r)]
    sn = int(r[0]) if isinstance(r[0], (int, float)) else None
    row += [None] * (NCOL - len(row))
    if sn in plan:
        row[32] = plan[sn][0]
    for i in ARRAY:
        if i < len(row):
            row[i] = None
    row[30] = isinstance(r[0], (int, float)) and int(r[0]) in cycle
    seed.append(row)
odd = [(x[0], x[2]) for x in seed if x[2] is not None and not isinstance(x[2], (int, float))]
print('non-date due dates (kept as typed, sorted last):', odd)
isn = lambda v: isinstance(v, (int, float))
seed.sort(key=lambda x: (not isn(x[2]), x[2] if isn(x[2]) else 0, x[0] if isn(x[0]) else 0))
missing = cycle - {int(x[0]) for x in seed if isinstance(x[0], (int, float))}
print('seed rows', len(seed), 'cycle', len(cycle), 'cycle not seeded', sorted(missing))

Q = [{'deleteSheet': {'sheetId': COM}}, {'deleteSheet': {'sheetId': FC}}] if REBUILD else []
# ---------------------------------------------------------------- COMMITMENTS
NR = R0 + len(seed) + 600
Q += [{'addSheet': {'properties': {'sheetId': COM, 'title': 'COMMITMENTS', 'index': 3,
                                   'gridProperties': {'rowCount': NR, 'columnCount': NCOL, 'frozenRowCount': 4, 'frozenColumnCount': 1},
                                   'tabColor': rgb(NAVY)}}},
      {'addSheet': {'properties': {'sheetId': FC, 'title': 'FORECAST', 'index': 4,
                                   'gridProperties': {'rowCount': 90, 'columnCount': 20, 'frozenRowCount': 2}, 'tabColor': rgb(NAVY)}}}]
Q.append(put(COM, 1, 1, [
    ['COMMITMENTS - payments due (from PG Funds Commitments, open rows as at 24-Nov-2026)', None, None, None, None, None, None, None,
     None, None, None, None, '=HYPERLINK("#gid=1885912721","<< DASHBOARD")'],
    ['Open items', f'=COUNTIF(AF5:AF,TRUE)', None, 'Open amount (AED)', '=SUMIFS(G5:G,AF5:AF,TRUE)', 'In 30-day cycle (AED)',
     '=SUMIFS(G5:G,AF5:AF,TRUE,AE5:AE,TRUE)', 'Overdue (AED)', f'=SUMIFS(G5:G,AF5:AF,TRUE,C5:C,"<="&TODAY())'],
    ['White columns: type. Grey columns calculate themselves. Amount AED: payments positive, receipts negative. '
     'Tick "In 30-day cycle" for what you plan to pay in the next 30 days - FUNDS POSITION forecast uses ticked rows only; '
     'FORECAST shows every open row. Forecast date = Planned pay date if typed, else Chq / Due date. Statuses ' + ', '.join(CLOSED) + ' do not count.'],
    [ARRAY.get(i, h) for i, h in enumerate(HEAD)]]))
for k in range(0, len(seed), 250):
    Q.append(put(COM, R0 + k, 1, seed[k:k + 250]))
Q += [{'updateCells': {'start': {'sheetId': COM, 'rowIndex': R0 - 1 + i, 'columnIndex': 32}, 'rows': [{'values': [{'note': plan[int(x[0])][1]}]}],
                       'fields': 'note'}} for i, x in enumerate(seed) if isinstance(x[0], (int, float)) and int(x[0]) in plan]
Q += [header(COM, 4, 1, 4, NCOL), bold(COM, 1, 1, 1, 1, 13), bold(COM, 2, 1, 2, 9),
      num(COM, 2, 5, 2, 5), num(COM, 2, 7, 2, 7), num(COM, 2, 9, 2, 9),
      fmt(COM, 3, 1, 3, 1, {'textFormat': {'italic': True, 'foregroundColor': rgb((0x47, 0x55, 0x69))}}, 'userEnteredFormat.textFormat')]
Q += [fmt(COM, R0, c + 1, NR, c + 1, DATE, 'userEnteredFormat.numberFormat') for c in DATE_COLS]
Q += [num(COM, R0, c + 1, NR, c + 1) for c in AMT_COLS]
Q += [shade(COM, R0, c + 1, NR, c + 1, GREY) for c in ARRAY]
Q += [{'setDataValidation': {'range': rng(COM, R0, 9, NR, 9), 'rule': {
          'condition': {'type': 'ONE_OF_LIST', 'values': [{'userEnteredValue': s} for s in STATUS]}, 'strict': False, 'showCustomUi': True}}},
      {'setDataValidation': {'range': rng(COM, R0, 8, NR, 8), 'rule': {
          'condition': {'type': 'ONE_OF_LIST', 'values': [{'userEnteredValue': s} for s in PAYFROM]}, 'strict': False, 'showCustomUi': True}}},
      {'setDataValidation': {'range': rng(COM, R0, 31, NR, 31), 'rule': {'condition': {'type': 'BOOLEAN'}}}}]
Q += [{'setDataValidation': {'range': rng(COM, R0, c + 1, NR, c + 1), 'rule': {'condition': {'type': 'DATE_IS_VALID'}, 'strict': False}}}
      for c in DATE_COLS]
Q.append({'setBasicFilter': {'filter': {'range': rng(COM, 4, 1, NR, NCOL)}}})
Q += widths(COM, [60, 80, 95, 120, 200, 240, 110, 120, 105, 80, 75, 60, 95, 160, 220, 90, 120, 95, 80, 95, 125, 95, 110, 120,
                  110, 80, 70, 95, 90, 160, 80, 90, 110, 100])

# ---------------------------------------------------------------- FUNDS POSITION M:Y
crit = f"{G('G')},{G('H')},$B{{r}},{G('AE')},TRUE,{G('AF')},TRUE"
win = lambda a, b, sign: f'-SUMIFS({crit},{G("AH")},">"&TODAY()+{a},{G("AH")},"<="&TODAY()+{b},{G("G")},"{sign}0")'
fp_rows = []
for r in range(13, 23):
    name = list(adv)[r - 13]
    fp_rows.append([adv[name][0] or None, f'=-SUMIFS({crit},{G("AH")},"<="&TODAY(),{G("G")},">0")'.format(r=r), adv[name][1] or None,
                    f'=E{r}+M{r}+N{r}+O{r}',
                    '=' + win(0, 7, '<').format(r=r), '=' + win(0, 7, '>').format(r=r), f'=P{r}+Q{r}+R{r}',
                    '=' + win(7, 15, '<').format(r=r), '=' + win(7, 15, '>').format(r=r), f'=S{r}+T{r}+U{r}',
                    '=' + win(15, 30, '<').format(r=r), '=' + win(15, 30, '>').format(r=r), f'=V{r}+W{r}+X{r}'])
Q += ([] if REBUILD else [{'appendDimension': {'sheetId': FP, 'dimension': 'COLUMNS', 'length': 15}}]) + [
      put(FP, 1, 13, [['=HYPERLINK("#gid=1885912721","<< DASHBOARD")']]),
      put(FP, 11, 13, [['FORECAST - commitments ticked "In 30-day cycle" on COMMITMENTS (payments negative, receipts positive). '
                        'Customer Advances / Internal Movement are typed.']]),
      put(FP, 12, 13, [['Customer Advances (AED)', 'Overdue Amounts (AED)', 'Internal Movement (AED)', 'Net Balance (AED)',
                        'Receipts in 7 Days', 'Due in 7 Days', 'Net Balance 7 Days', 'Receipts in 15 Days', 'Due in 15 Days',
                        'Net Balance 15 Days', 'Receipts in 30 Days', 'Due in 30 Days', 'Net Balance 30 Days']]),
      put(FP, 13, 13, fp_rows),
      put(FP, 23, 13, [[f'=SUM({c}13:{c}22)' for c in 'MNOPQRSTUVWXY']]),
      {'copyPaste': {'source': rng(FP, 11, 2, 11, 2), 'destination': rng(FP, 11, 13, 11, 13), 'pasteType': 'PASTE_FORMAT'}},
      {'copyPaste': {'source': rng(FP, 12, 5, 23, 5), 'destination': rng(FP, 12, 13, 23, 25), 'pasteType': 'PASTE_FORMAT'}},
      fmt(FP, 13, 13, 22, 13, {'backgroundColor': rgb((0xFF, 0xF7, 0xD6))}, 'userEnteredFormat.backgroundColor'),
      fmt(FP, 13, 15, 22, 15, {'backgroundColor': rgb((0xFF, 0xF7, 0xD6))}, 'userEnteredFormat.backgroundColor'),
      shade(FP, 13, 16, 23, 16, GREY), shade(FP, 13, 19, 23, 19, GREY), shade(FP, 13, 22, 23, 22, GREY), shade(FP, 13, 25, 23, 25, GREY),
      {'setDataValidation': {'range': rng(FP, 12, 13, 23, 25)}},                 # PASTE_FORMAT brings E's rules along
      fmt(FP, 11, 2, 11, 13, {'wrapStrategy': 'OVERFLOW_CELL'}, 'userEnteredFormat.wrapStrategy'),
      {'updateDimensionProperties': {'range': {'sheetId': FP, 'dimension': 'ROWS', 'startIndex': 10, 'endIndex': 11},
                                     'properties': {'pixelSize': 30}, 'fields': 'pixelSize'}}]
Q += widths(FP, [20] + [115] * 13, start=11)

# ---------------------------------------------------------------- FORECAST
def block(r0, title, key, cols, n, extra='', names=None):
    """One formula table: names spilled by SORT(UNIQUE(FILTER())), one SUMIFS per window."""
    c0 = ord(key[0]) - 64
    keycol = G(key[1])
    flt = f'{G("AF")}=TRUE,{keycol}<>""' + (f',REGEXMATCH(UPPER({G("H")}),"ESCROW")' if extra else '')
    base = f'{G("G")},{keycol},${key[0]}{{r}},{G("AF")},TRUE' + (f',{G("H")},"*ESCROW*"' if extra else '')
    out = [put(FC, r0, c0, [[title]]), put(FC, r0 + 1, c0, [[k for k, _ in cols]]),
           put(FC, r0 + 2, c0, [[x] for x in names] if names else [[f'=IFERROR(SORT(UNIQUE(FILTER({keycol},{flt}))),"")']])]
    rows = []
    for r in range(r0 + 2, r0 + 2 + n):
        rows.append([f.format(r=r, base=base.format(r=r), k=key[0]) if f else None for _, f in cols[1:]])
    out.append(put(FC, r0 + 2, c0 + 1, rows))
    tot = r0 + 2 + n
    out.append(put(FC, tot, c0, [['Total'] + [f'=SUM({chr(64 + c0 + i)}{r0 + 2}:{chr(64 + c0 + i)}{tot - 1})' for i in range(1, len(cols))]]))
    out += [header(FC, r0 + 1, c0, r0 + 1, c0 + len(cols) - 1), bold(FC, r0, c0, r0, c0, 11), bold(FC, tot, c0, tot, c0 + len(cols) - 1),
            shade(FC, tot, c0, tot, c0 + len(cols) - 1), num(FC, r0 + 2, c0 + 1, tot, c0 + len(cols) - 1)]
    return out


S = lambda cond: '=IF(${k}{r}="","",SUMIFS({base}' + cond + '))'
CD = G('AH')
weeks = [('Overdue', S(f',{CD},"<="&TODAY()')),
         ('Days 1-7', S(f',{CD},">"&TODAY(),{CD},"<="&TODAY()+7')),
         ('Days 8-14', S(f',{CD},">"&TODAY()+7,{CD},"<="&TODAY()+14')),
         ('Days 15-21', S(f',{CD},">"&TODAY()+14,{CD},"<="&TODAY()+21')),
         ('Days 22-30', S(f',{CD},">"&TODAY()+21,{CD},"<="&TODAY()+30'))]
WK = lambda k: ([(k, None)] + weeks +
                [('Total due within 30 days', '=IF(${k}{r}="","",SUM(' + '{c1}{r}:{c2}{r}))'),
                 ('Later / no due date', '=IF(${k}{r}="","",{tot}{r}-{sum}{r})'), ('Total open', S(''))])
months = [('Overdue', S(f',{CD},"<="&TODAY()')), ('This month', S(f',{CD},">"&TODAY(),{CD},"<="&EOMONTH(TODAY(),0)'))]
months += [(f'Month +{m}', S(f',{CD},">"&EOMONTH(TODAY(),{m - 1}),{CD},"<="&EOMONTH(TODAY(),{m})')) for m in range(1, 6)]
months += [('Later', S(f',{CD},">"&EOMONTH(TODAY(),5)')), ('No due date', '=IF(${k}{r}="","",{tot}{r}-SUM({c1}{r}:{c2}{r}))'),
           ('Total open', S(''))]


def fill(cols, c0):
    L = lambda i: chr(64 + c0 + i)
    n = len(cols)
    out = []
    for name, f in cols:
        if f and '{c1}' in f and 'SUM(' in f and 'tot' not in f:            # 30-day total = days 1-7 .. 22-30
            f = f.replace('{c1}', L(2)).replace('{c2}', L(5))
        elif f and '{sum}' in f:                                              # later = total open - overdue - 30-day total
            f = f.replace('{tot}', L(n - 1)).replace('{sum}', L(1) + '{r}-' + L(6))
        elif f and '{tot}' in f:                                              # no due date = total open - the dated columns
            f = f.replace('{tot}', L(n - 1)).replace('{c1}', L(1)).replace('{c2}', L(n - 3))
        out.append((name, f))
    return out


Q += [put(FC, 1, 1, [['FUNDS FORECAST - every open COMMITMENTS row (payments positive, receipts negative)', None, None, None, None,
                      None, None, None, None, None, '=HYPERLINK("#gid=1885912721","<< DASHBOARD")']]),
      put(FC, 2, 1, [['As at', '=TODAY()', 'Months: This month = rest of the current month; Month +1 = next calendar month.']]),
      bold(FC, 1, 1, 1, 1, 13), fmt(FC, 2, 2, 2, 2, DATE, 'userEnteredFormat.numberFormat')]
Q += block(4, 'COMMITMENTS BY BANK - next 30 days', 'A' + 'H', fill(WK('Pay from'), 1), 22)
Q += block(4, 'COMMITMENTS BY PROJECT - next 30 days', 'K' + 'B', fill(WK('Project'), 11), 22)
mcols = fill([('Project', None)] + months, 1)
Q += block(32, 'FORECAST BY PROJECT - by month', 'A' + 'B', mcols, 22)
# every escrow project is listed even with nothing planned against it (PRY: PG Funds has no row paid from its escrow)
ESC = [('2. PBR1', 6), ('3. PBR2', 7), ('4. PRY', 8)]                 # project -> FUNDS POSITION escrow row
Q += block(60, 'ESCROW FORECAST BY PROJECT - paid from escrow accounts, by month', 'A' + 'B', mcols, 12, extra='escrow',
           names=[p for p, _ in ESC])
Q += [put(FC, 61, 12, [['Escrow balance (AED)', 'Left after commitments (AED)']]),
      put(FC, 62, 12, [[f"='FUNDS POSITION'!E{r}", f'=L{62 + i}-K{62 + i}'] for i, (_, r) in enumerate(ESC)]),
      put(FC, 74, 12, [['=SUM(L62:L73)', '=SUM(M62:M73)']]),
      {'copyPaste': {'source': rng(FC, 61, 11, 74, 11), 'destination': rng(FC, 61, 12, 74, 13), 'pasteType': 'PASTE_FORMAT'}}]
MLAB = [['=TEXT(TODAY(),"mmm-yy")&" (rest)"'] + [f'=TEXT(EOMONTH(TODAY(),{m - 1})+1,"mmm-yy")' for m in range(1, 6)]]
Q += [put(FC, 33, 3, MLAB), put(FC, 61, 3, MLAB)]
Q += widths(FC, [150, 105, 105, 105, 105, 105, 105, 115, 115, 110, 150, 105, 105, 105, 105, 105, 115, 115, 110])

# ---------------------------------------------------------------- DASHBOARD: directory, links, tile
dr = [[f'=HYPERLINK("#gid={g}","{t}")', f'=IFERROR(INDEX(ACCOUNTS!$E:$E,MATCH("{t}",ACCOUNTS!$K:$K,0)),"")',
       f'=IFERROR(INDEX(ACCOUNTS!$F:$F,MATCH("{t}",ACCOUNTS!$K:$K,0)),"")', f"='{t}'!H6", f"='{t}'!K6", g] for t, g in TABS]
wr = [[f'=HYPERLINK("#gid={g}","{t}")', d, None, None, None, g] for t, g, d in WORK]
d0 = 12
Q += [put(DASH, 10, 15, [['ACCOUNT DIRECTORY - click a name to open its statement (every line with running balance)']]),
      put(DASH, 11, 15, [['Statement sheet', 'Entity', 'Type', 'Balance PGRE (AED)', 'Lines', 'gid']]),
      put(DASH, d0, 15, dr),
      put(DASH, d0 + len(dr) + 1, 15, [['WORKING SHEETS']]),
      put(DASH, d0 + len(dr) + 2, 15, wr),
      header(DASH, 11, 15, 11, 20), bold(DASH, 10, 15, 10, 15, 11), bold(DASH, d0 + len(dr) + 1, 15, d0 + len(dr) + 1, 15),
      num(DASH, d0, 18, d0 + len(dr), 18),
      fmt(DASH, d0, 20, d0 + len(dr) + len(wr) + 2, 20, {'textFormat': {'foregroundColor': rgb((0x9C, 0xA3, 0xAF)), 'fontSize': 8}},
          'userEnteredFormat.textFormat')]
Q += widths(DASH, [20, 190, 60, 110, 130, 85, 45], start=13)
DIR = f'$O${d0}:$T${d0 + len(dr) + len(wr) + 2}'
Q.append(put(DASH, 12, 1, [[f'=HYPERLINK("#gid={GID[FP_ROWS[r]]}",\'FUNDS POSITION\'!B{r})'] for r in range(13, 23)]))
Q.append(put(DASH, 12, 10, [[f'=HYPERLINK("#gid={GID[t]}",\'FUNDS POSITION\'!B{r})']
                             for r, t in ((6, 'PBR1-Escrow-RAK'), (7, 'PBR2-Escrow-MSHQ'), (8, 'PRY-UBL (IC3) Escrow'))]))
Q.append(put(DASH, 30, 11, [[f'=IF(ACCOUNTS!K{i - 26}="","(LEDGER / STATEMENT)",IFERROR(HYPERLINK("#gid="&VLOOKUP(ACCOUNTS!K{i - 26},'
                              f'{DIR},6,FALSE),ACCOUNTS!K{i - 26}),ACCOUNTS!K{i - 26}))'] for i in range(30, 71)]))
Q += [{'copyPaste': {'source': rng(DASH, 6, 5, 7, 6), 'destination': rng(DASH, 6, 7, 7, 8), 'pasteType': 'PASTE_FORMAT'}},
      put(DASH, 6, 7, [['NET AFTER 30-DAY COMMITMENTS'], ["='FUNDS POSITION'!Y23"]])]
# back link on every statement tab (row 1, column M is free)
Q += [put(g, 1, 13, [['=HYPERLINK("#gid=1885912721","<< DASHBOARD")']]) for _, g in TABS]

json.dump({'requests': Q}, open(OUT, 'w'))
print('requests', len(Q), 'bytes', len(json.dumps(Q)))
