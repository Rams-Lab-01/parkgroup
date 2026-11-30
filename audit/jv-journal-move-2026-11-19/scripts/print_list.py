"""A4 print-ready list of the entries named in the 31-Oct reconciliation that stay in Journal Voucher."""
import json, collections, datetime, sys
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.worksheet.properties import PageSetupProperties
sys.argv = ['x']
from classify import L, d

NAVY, CYAN, PANEL, LINE = '203068', '38BDF8', 'F2F4F8', 'C9D1E0'
DM = {m['id']: m for m in d['moves']}
S = [s for s in json.load(open('recon31_still_in_jv.json')) if s['reason']]
WHY = {  # reason key -> (group title, what has to happen first)
    'register: REVERSE': ('To be reversed', 'Reverse and re-book as listed in the 18-Nov reconciliation register.'),
    'recon: lump / month-end / split': ('Lump / month-end / split entry', 'Split into the individual bank lines it covers, then move.'),
    'recon: duplicate, to cancel': ('Duplicate - to cancel', 'Cancel the duplicate; the original entry stays.'),
    'blocked: no target journal in this company': ('Transfer - no Interbank journal', 'Create an Interbank journal in this company, then move.'),
    'register: AMEND': ('To be amended', 'Amend as listed in the register, then move.'),
    'register: AMEND/REVERSE': ('To be amended', 'Amend as listed in the register, then move.'),
}
ORDER = ['To be reversed', 'Lump / month-end / split entry', 'Duplicate - to cancel', 'Transfer - no Interbank journal', 'To be amended']
thin = Side(style='thin', color=LINE)
B = Border(left=thin, right=thin, top=thin, bottom=thin)
H = Font(name='Calibri', bold=True, color='FFFFFF', size=10)
F = Font(name='Calibri', size=9.5)
HF, ZF = PatternFill('solid', fgColor=NAVY), PatternFill('solid', fgColor=PANEL)
WRAP = Alignment(wrap_text=True, vertical='top')


def co_name(n):
    return ' '.join(w if w in ('LLC', 'FZE', 'L.L.C') else w.capitalize() for w in n.split()).replace('I N V', 'INV')


def page(ws, landscape, title):
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.orientation = 'landscape' if landscape else 'portrait'
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.page_margins.left = ws.page_margins.right = 0.4
    ws.page_margins.top, ws.page_margins.bottom, ws.page_margins.header, ws.page_margins.footer = 0.75, 0.6, 0.3, 0.3
    ws.print_options.horizontalCentered = True
    ws.oddHeader.left.text = '&"Calibri,Bold"&9Park Group'
    ws.oddHeader.right.text = f'&"Calibri"&9{title}'
    ws.oddFooter.left.text = '&"Calibri"&8Prepared 19-Nov-2026  |  Source: PGRE (live) and PGD-Bank-Reconciliation-31Oct2026.xlsx'
    ws.oddFooter.right.text = '&"Calibri"&8Page &P of &N'
    ws.sheet_view.showGridLines = False


rows = []
for s in S:
    g, act = WHY[s['reason'][0]]
    m = DM[s['id']]
    rows.append(dict(g=g, act=act, name=s['name'], date=datetime.date.fromisoformat(m['date']), co=co_name(s['company']),
                     ref=' '.join((m.get('ref') or '').split()), amt=round(sum(l['debit'] for l in L[s['id']]), 2),
                     type=s['cat'][3:].split(' (')[0].capitalize()))
rows.sort(key=lambda r: (ORDER.index(r['g']), r['co'], r['date'], r['name']))
grp = collections.OrderedDict((g, [x for x in rows if x['g'] == g]) for g in ORDER)
wb = Workbook()

# ---------- Summary (A4 portrait) ----------
ws = wb.active; ws.title = 'Summary'; page(ws, False, 'Journal Voucher - entries not moved')
for col, w in zip('ABCD', (34, 10, 17, 50)): ws.column_dimensions[col].width = w
ws['A1'] = 'Journal Voucher entries not moved'; ws['A1'].font = Font(name='Calibri', bold=True, size=18, color=NAVY)
ws.row_dimensions[1].height = 28
ws['A2'] = 'Entries named in the 31-Oct-2026 bank reconciliation that remain in Journal Voucher (MISC) in PGRE'
ws['A3'] = 'Status as at 19-Nov-2026'
for a in ('A2', 'A3'): ws[a].font = Font(name='Calibri', size=10.5, color='5A6478')
ws.merge_cells('A2:D2'); ws.merge_cells('A3:D3')
ws.row_dimensions[4].height = 5
for c in 'ABCD': ws[f'{c}4'].fill = PatternFill('solid', fgColor=CYAN)

r = 6
ws.cell(r, 1, 'Result of the move').font = Font(name='Calibri', bold=True, size=12, color=NAVY); r += 1
for k, v in [('Entries moved to the Bank and Cash journals', 1892),
             ('Cash payments awaiting the voucher signed by the recipient', 310),
             ('Entries in this reconciliation that stay in Journal Voucher', len(rows))]:
    ws.cell(r, 1, k).font = F
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=3)
    c = ws.cell(r, 4, v); c.font = Font(name='Calibri', bold=True, size=11, color=NAVY); c.number_format = '#,##0'
    c.alignment = Alignment(horizontal='left')
    for cc in range(1, 5): ws.cell(r, cc).border = Border(bottom=thin)
    ws.row_dimensions[r].height = 18; r += 1
r += 1
ws.cell(r, 1, 'Why the remaining entries stay').font = Font(name='Calibri', bold=True, size=12, color=NAVY); r += 1
for i, h in enumerate(['Reason', 'Entries', 'Amount (AED)', 'What has to happen first'], 1):
    c = ws.cell(r, i, h); c.font = H; c.fill = HF; c.border = B
    c.alignment = Alignment(vertical='center', horizontal='right' if i in (2, 3) else 'left')
ws.row_dimensions[r].height = 20; r += 1
top = r
for n, (g, xs) in enumerate(grp.items()):
    for i, v in enumerate([g, len(xs), sum(x['amt'] for x in xs), xs[0]['act'] if xs else ''], 1):
        c = ws.cell(r, i, v); c.font = F; c.border = B
        c.alignment = Alignment(wrap_text=True, vertical='top', horizontal='right' if i in (2, 3) else 'left')
        if n % 2: c.fill = ZF
    ws.cell(r, 3).number_format = '#,##0.00'; ws.row_dimensions[r].height = 28; r += 1
for i, v in enumerate(['Total', f'=SUM(B{top}:B{r - 1})', f'=SUM(C{top}:C{r - 1})', ''], 1):
    c = ws.cell(r, i, v); c.font = Font(name='Calibri', bold=True, size=10, color=NAVY)
    c.border = Border(top=Side(style='medium', color=NAVY), bottom=thin)
    c.alignment = Alignment(horizontal='right' if i in (2, 3) else 'left')
ws.cell(r, 3).number_format = '#,##0.00'; ws.row_dimensions[r].height = 18; r += 2
notes = ['Notes',
         'Amount is the entry total (sum of its debit lines), as posted in PGRE.',
         'Entries that moved kept their lines, amounts, dates and accounts. Each has a new number in its new journal, '
         'its reference starts with "Was MISC/..." and it carries a note with the reason and the supporting bank line.',
         'Cash rule: a cash receipt needs no supporting document; a cash payment needs only the voucher signed by the '
         'recipient. Ibrahim and Azzum have a To-Do on each cash payment that has no voucher attached.',
         'The full list of the remaining entries is on the Entries sheet, grouped by reason.']
for k, t in enumerate(notes):
    c = ws.cell(r, 1, t); ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)
    c.font = Font(name='Calibri', bold=not k, size=10 if not k else 9, color=NAVY if not k else '3A4458'); c.alignment = WRAP
    ws.row_dimensions[r].height = 16 if len(t) < 110 else 28 if len(t) < 220 else 40; r += 1
ws.print_area = f'A1:D{r - 1}'

# ---------- Entries (A4 landscape) ----------
ws = wb.create_sheet('Entries'); page(ws, True, 'Journal Voucher - entries not moved (detail)')
cols = [('No.', 5), ('Entry', 18), ('Date', 12), ('Company', 30), ('Type', 30), ('Reference / description', 52), ('Amount (AED)', 15)]
for i, (h, w) in enumerate(cols, 1):
    ws.column_dimensions[chr(64 + i)].width = w
    c = ws.cell(1, i, h); c.font = H; c.fill = HF; c.border = B
    c.alignment = Alignment(vertical='center', horizontal='right' if i == 7 else 'left', wrap_text=True)
ws.row_dimensions[1].height = 22
ws.print_title_rows = '1:1'; ws.freeze_panes = 'A2'
r, n = 2, 0
for g, xs in grp.items():
    if not xs: continue
    c = ws.cell(r, 1, f'{g}  -  {len(xs)} entries, AED {sum(x["amt"] for x in xs):,.2f}.   {xs[0]["act"]}')
    c.font = Font(name='Calibri', bold=True, size=10, color=NAVY); c.alignment = Alignment(vertical='center')
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=7); ws.row_dimensions[r].height = 18
    for i in range(1, 8): ws.cell(r, i).border = B; ws.cell(r, i).fill = PatternFill('solid', fgColor='DCEFFB')
    r += 1
    for k, x in enumerate(xs):
        n += 1
        for i, v in enumerate([n, x['name'], x['date'], x['co'], x['type'], x['ref'], x['amt']], 1):
            c = ws.cell(r, i, v); c.font = F; c.border = B
            c.alignment = Alignment(wrap_text=True, vertical='top', horizontal='right' if i == 7 else ('center' if i in (1, 3) else 'left'))
            if k % 2: c.fill = ZF
        ws.cell(r, 3).number_format = 'DD-MMM-YYYY'; ws.cell(r, 7).number_format = '#,##0.00'
        ws.row_dimensions[r].height = 13 * max(1, -(-len(x['ref']) // 60), -(-len(x['type']) // 34), -(-len(x['co']) // 34))
        r += 1
ws.print_area = f'A1:G{r - 1}'
out = r'C:/Parkgroup Data/reports/JV-Still-In-Journal-Voucher-31Oct-Recon-19Nov2026.xlsx'
wb.save(out); print('saved', n, 'entries', {g: len(x) for g, x in grp.items()})
