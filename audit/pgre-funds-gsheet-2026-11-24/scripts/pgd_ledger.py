"""PGD Funds mirror ledger: only the PGRE lines on accounts that PG Funds tracks, in a short report layout.

Owner 24 Nov: new Google Sheet for PG Funds = mirror ledger only; PGRE FUNDS keeps the full ledger.
Runs on the VPS against an xlsx export of the live PGRE FUNDS sheet.
usage: python3 pgd_ledger.py live.xlsx out.xlsx
"""
import sys
from openpyxl import load_workbook, Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.formatting.rule import FormulaRule

# PGRE account id -> (entity, PG Funds sheet). Same list as the n8n "Keep PG Funds accounts" node.
PGF = {4641: ('PBR1', 'PBR1-UBL'), 4642: ('PBR1', 'PBR1-FAB'), 4650: ('PBR1', 'PBR1-Escrow-RAK'),
       4651: ('PBR1', 'PBR1-Escrow-RAK Retention'), 4639: ('PBR1', 'Cash AJ'), 6531: ('PBR1', 'Cash-Deca-PBR1'),
       4638: ('PBR1', 'Merchant Account'), 4259: ('PBR2', 'PBR2-MSHQ'), 4260: ('PBR2', 'PBR2-Escrow-MSHQ'),
       4261: ('PBR2', 'PBR2-Escrow-MSHQ Retention'), 4273: ('PBR2', 'Cash-Deca-PBR2'), 2645: ('PRY', 'IC3-UBL-PBR1'),
       6510: ('PRY', 'PRY-UBL (IC3)'), 6513: ('PRY', 'PRY-UBL (IC3) Escrow'), 6753: ('PRY', 'PRY-UBL (IC3) Retention'),
       2647: ('PRY', 'AlaanCard'), 6515: ('PRY', 'Noqoodi'), 1330: ('PH', 'PH-MSHQ'), 6504: ('PH', 'PH-UBL'),
       1324: ('PH', 'AlaanCard'), 5050: ('PGI', 'PGI_MSHQ_PGS'), 717: ('PGI', 'Cash Account'), 5051: ('PGI', 'Cash Account'),
       5052: ('PGI', 'Cash AJ'), 5056: ('PGI', 'AlaanCard'), 2165: ('PGS', 'PGI_MSHQ_USD'), 2375: ('PGS', 'PGI_MSHQ_PGS'),
       2206: ('PGS', 'CASH_PGS_HO'), 6485: ('PGS', 'CASH_PGS_GT'), 2241: ('PGS', 'AlaanCard')}
# PG Funds balance at upload: PGD-Funds (3).xlsx FUNDS POSITION 24112026 1100HRS, else the sheet's own totals row
FP = {4650: 30532675.93, 4651: 1734437.89, 4260: 29283512.96, 4261: 1541522.00, 6513: 6361785.50, 6753: 67987.96,
      4641: 117947.91, 4642: 1657.50, 4259: 54703.78, 6510: 260682.38, 6504: 184.90, 2375: 438263.71, 5050: 0, 2165: 0,
      717: 630588.89, 2206: 0}
TOT = {1330: 0, 4638: 0, 6485: 0, 5056: 4236.82, 6515: 29759.90, 6531: 460961.59, 4273: 423767.19, 5052: 281099.20}
PGF_BAL = {**FP, **TOT}
HDR = ['Date', 'Entity', 'PG Funds Account', 'PGRE Account', 'Journal Entry', 'Partner', 'Description', 'Reference',
       'Inflow', 'Outflow', 'Net', 'Status', 'Line ID', 'Synced At']
WIDTH = [12, 8, 26, 30, 20, 30, 44, 22, 15, 15, 15, 12, 10, 18]


def main():
    src = load_workbook(sys.argv[1], read_only=True, data_only=True)['LEDGER']
    it = src.iter_rows(values_only=True)
    h = {k: i for i, k in enumerate(next(it)) if k}
    rows, skipped = [], 0
    for r in it:
        if r[h['Line ID']] in (None, ''):
            continue
        acc = int(r[h['Account ID']])
        if acc not in PGF:
            skipped += 1
            continue
        g = lambda k: r[h[k]] if k in h and r[h[k]] is not None else ''
        rows.append([g('Date'), *PGF[acc], g('Account'), g('Journal Entry'), g('Partner'), g('Label'), g('Reference'),
                     g('Debit') or 0, g('Credit') or 0, g('Balance') or 0, g('Sync Status'), int(g('Line ID')), g('Synced At')])
    rows.sort(key=lambda x: (str(x[0]), x[12]))

    wb = Workbook(); ws = wb.active; ws.title = 'LEDGER'
    ws.append(HDR)
    for x in rows:
        ws.append(x)
    navy = PatternFill('solid', fgColor='203068')
    for c in ws[1]:
        c.font, c.fill = Font(bold=True, color='FFFFFF'), navy
        c.alignment = Alignment(vertical='center', wrap_text=True)
    for i, w in enumerate(WIDTH):
        ws.column_dimensions[chr(65 + i)].width = w
    n = len(rows) + 1
    for row in ws.iter_rows(min_row=2, max_row=n):
        row[0].number_format = 'dd-mmm-yyyy'
        for c in row[8:11]:
            c.number_format = '#,##0.00;[Red](#,##0.00);"-"'
    ws.freeze_panes = 'D2'
    ws.auto_filter.ref = f'A1:N{n}'
    # whole columns so rows the sync appends later are coloured too
    ws.conditional_formatting.add('A2:N50000', FormulaRule(formula=['$L2="Back-dated"'], fill=PatternFill('solid', fgColor='FEF3C7')))
    ws.conditional_formatting.add('A2:N50000', FormulaRule(formula=['$L2="Not posted"'], font=Font(color='98A2B3', italic=True)))
    ws.conditional_formatting.add('A2:N50000', FormulaRule(formula=['$L2="New"'], fill=PatternFill('solid', fgColor='E0F2FE')))
    wb.save(sys.argv[2])

    assert all(x[2] for x in rows) and len({x[12] for x in rows}) == len(rows), 'missing account or duplicate Line ID'
    print('kept', len(rows), 'lines on', len({x[3] for x in rows}), 'accounts; dropped', skipped, 'lines not in PG Funds;',
          'net', round(sum(x[10] for x in rows), 2), '; dates', rows[0][0], '->', rows[-1][0])


if __name__ == '__main__':
    main()
