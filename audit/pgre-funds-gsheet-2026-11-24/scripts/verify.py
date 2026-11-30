"""Check the recalculated workbook against the PGRE pull: every account balance, running balance, checks, no error cells."""
import sys, json, openpyxl
f = sys.argv[1]; meta = json.load(open(sys.argv[2]))
wb = openpyxl.load_workbook(f, data_only=True)
bad = 0
for s, exp in meta['expect'].items():
    ws = wb[s]; got = ws['H6'].value
    ok = abs((got or 0) - exp) < 0.005 and ws['M6'].value in ('OK', '-') and ws['K6'].value is not None
    bad += not ok
    if not ok: print('MISMATCH', s, got, exp, ws['M6'].value)
errs = [(ws.title, c.coordinate, c.value) for ws in wb.worksheets for row in ws.iter_rows() for c in row
        if isinstance(c.value, str) and c.value.startswith('#')]
db = wb['DASHBOARD']
print('accounts checked', len(meta['expect']), 'mismatches', bad, 'error cells', len(errs), errs[:5])
print('checks', [db.cell(r, 13).value for r in range(18, 22)], 'lines', db['H2'].value, '/', meta['lines'])
print('tiles', [db.cell(7, c).value for c in (1, 3, 5, 7, 9, 11)])
print('LEDGER total', round(sum(c.value or 0 for c in wb['LEDGER']['J'][1:]), 2), 'expected', meta['total'])
print('STATEMENT', wb['STATEMENT']['A1'].value, wb['STATEMENT']['H6'].value, wb['STATEMENT']['M6'].value)
