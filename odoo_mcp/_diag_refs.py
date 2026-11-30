import sys
sys.path.insert(0, r'C:\Parkgroup Data\odoo_mcp')
from sgc_target_read import connect, rpc
from collections import Counter

creds, uid, rid = connect()
db = creds['ODOO_DB']


def kw(model, method, args, kwargs=None):
    return rpc(creds['ODOO_URL'], 'object', 'execute_kw',
               [db, uid, creds['ODOO_API_KEY'], model, method, args, kwargs or {}], rid)


RUN_CD = '2026-10-08 06:12:02'
moves = kw('account.move', 'search_read', [], {
    'domain': [['create_date', '=', RUN_CD]],
    'fields': ['id', 'state', 'move_type', 'company_id', 'journal_id'], 'limit': 0})
pays = kw('account.payment', 'search_read', [], {
    'domain': [['create_date', '=', RUN_CD]],
    'fields': ['id', 'state', 'company_id', 'journal_id'], 'limit': 0})
print('run-created moves    :', len(moves), dict(Counter(m['state'] for m in moves)))
print('run-created payments :', len(pays), dict(Counter(p['state'] for p in pays)))

ids = [m['id'] for m in moves]
pids = [p['id'] for p in pays]

# are these moves referenced elsewhere? reconciled / origin / reversal
rec = kw('account.move', 'search_count', [[['reconciled_line_ids', 'in', []]]] if False else [[]])
ref = kw('account.partial.reconcile', 'search_read', [], {
    'domain': [], 'fields': [], 'limit': 1})
print('partial reconciles referencing run moves:',
      kw('account.move', 'search_count', [[['reconciled_entry_ids', 'in', ids]]]))
print('partial reconciles referencing run payments:',
      kw('account.partial.reconcile', 'search_count', [[['debit_move_id', 'in', pids]]]))

# does anything else point at these moves (e.g. our own escrow/pdc models)?
print()
print('=== company/journal consistency check on run records ===')
bad = 0
for m in moves:
    mcid = (m['company_id'] or [0])[0]
    jcid = kw('account.journal', 'search_read', [[(m['journal_id'] or [0])[0]]],
               {'fields': ['company_id'], 'limit': 1})
    jc = (jcid[0]['company_id'] or [0])[0] if jcid else None
    if jc is not None and jc != mcid:
        bad += 1
print('run moves whose journal company != move company:', bad, 'of', len(moves))