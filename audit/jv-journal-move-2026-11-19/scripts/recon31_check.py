"""Entries named in PGD-Bank-Reconciliation-31Oct2026.xlsx that are still in Journal Voucher (live), resolved per company
(MISC numbers repeat across companies): company from the bank label / sheet prefix, else the row date."""
import openpyxl, re, json, collections, sys, datetime
sys.argv = ['x']
from mover import RPC, DB, UID, KEY
from classify import classify, d
from proof import lab2gl, REGL
from classify import L
r = lambda m, meth, *a, **k: RPC.execute_kw(DB, UID, KEY, m, meth, list(a), k)
PRE = {'PBR1': 'PARK REAL ESTATE DEVELOPMENT', 'PBR2': 'PBR REAL ESTATE', 'PRY': 'PARK RESIDENCY', 'PH': 'PARK HOMES', 'PGI': 'PARK I N V'}
BYNAME = collections.defaultdict(list)
for m in d['moves']: BYNAME[m['name']].append(m)
PAT = re.compile(r'MISC/\d{4}/\d{2}/\d{4}')
hits, amb, cash_sec = {}, [], ''
wb = openpyxl.load_workbook(r'C:/Parkgroup Data/reports/PGD-Bank-Reconciliation-31Oct2026.xlsx', read_only=True)
for ws in wb.worksheets:
    for row in ws.iter_rows(values_only=True):
        txt = ' | '.join(str(x) for x in row if x is not None)
        names = PAT.findall(txt)
        if not names: continue
        co = None
        if ws.title == 'ITEMS' and str(row[0]).strip() in lab2gl: co = lab2gl[str(row[0]).strip()][0]
        elif ws.title.split()[0] in PRE: co = PRE[ws.title.split()[0]]
        dates = {x.date() for x in row if isinstance(x, datetime.datetime)}
        if ws.title == 'CASH' and row[0] and not isinstance(row[0], datetime.datetime) and row[1] is None: cash_sec = str(row[0])[:45]
        sec = (str(row[1])[:40] + ' :: ' + str(row[9])[:45]) if ws.title == 'ITEMS' else (f"CASH :: {cash_sec} :: {str(row[5])[:40]}" if ws.title == 'CASH' else ws.title)
        for n in set(names):
            c = BYNAME.get(n, [])
            if co: c = [m for m in c if m['company_id'][1].strip().upper().startswith(co.upper()[:14])]
            if len(c) > 1 and dates: c = [m for m in c if datetime.date.fromisoformat(m['date']) in dates] or c
            amts = {round(abs(x), 2) for x in row if isinstance(x, (int, float)) and not isinstance(x, bool) and abs(x) >= 0.01}
            if len(c) > 1 and amts:
                c = [m for m in c if amts & {round(max(l['debit'], l['credit']), 2) for l in L[m['id']]}] or c
            if len(c) == 1: hits.setdefault(c[0]['id'], set()).add(sec)
            else: amb.append((ws.title, n, len(c), [m['company_id'][1][:20] for m in c], sorted(dates)[:1], txt[:80]))
ids = sorted(hits)
live = {m['id']: m for m in r('account.move', 'read', ids, fields=['name', 'journal_id', 'state', 'company_id'])}
DM = {m['id']: m for m in d['moves']}
c, still = collections.Counter(), []
for i in ids:
    m = live[i]
    if m['journal_id'][1] != 'Journal Voucher': c['already moved'] += 1; continue
    acts = sorted({x['action'] for l in L[i] for x in REGL.get(l['id'], [])})
    still.append(dict(id=i, name=m['name'], state=m['state'], company=m['company_id'][1].strip(), cat=classify(DM[i]),
                      where=sorted(hits[i]), register=acts)); c['STILL in JV'] += 1
print(len(ids), 'entries resolved:', dict(c), '| unresolved refs:', len(amb), amb[:5])
json.dump(still, open('recon31_still_in_jv.json', 'w'), indent=1)
