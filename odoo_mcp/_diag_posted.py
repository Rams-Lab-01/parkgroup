import sys
sys.path.insert(0, r'C:\Parkgroup Data\odoo_mcp')
from sgc_target_read import connect, rpc

creds, uid, rid = connect()
db = creds['ODOO_DB']


def kw(model, method, args, kwargs=None):
    return rpc(creds['ODOO_URL'], 'object', 'execute_kw',
               [db, uid, creds['ODOO_API_KEY'], model, method, args, kwargs or {}], rid)


RUN_CD = '2026-10-08 06:12:02'
moves = kw('account.move', 'search_read', [], {
    'domain': [['create_date', '=', RUN_CD], ['state', '=', 'posted']],
    'fields': ['id', 'name', 'move_type', 'company_id', 'amount_total'], 'limit': 0})
ids = [m['id'] for m in moves]
print('posted run moves:', len(ids))

# what references them?
for model, fld, label in [
    ('account.partial.reconcile', 'debit_move_id', 'partial reconcile (debit)'),
    ('account.move.line', 'move_id', 'move lines'),
    ('account.payment', 'move_id', 'payment move links'),
]:
    try:
        n = kw(model, 'search_count', [[[fld, 'in', ids]]])
        print('  %-28s -> %s' % (label, n))
    except SystemExit as e:
        print('  %-28s -> n/a' % label)

# custom-module side effects referencing those moves
for model in ['sgc.pdc.cheque', 'escrow.allocation', 'escrow.release']:
    try:
        n = kw(model, 'search_count', [[]])
        print('  %-28s total rows %s' % (model, n))
    except SystemExit:
        print('  %-28s not installed' % model)

print()
print('=== posted run moves by company ===')
from collections import Counter
for k, v in Counter((m['company_id'] or [0])[1] for m in moves).most_common():
    print('  %-46s %s' % (k, v))
print()
print('sample posted run moves:')
for m in moves[:6]:
    print('   %-8s %-12s %-44s %s' % (m['name'], m['move_type'],
                                      (m['company_id'] or [0])[1][:44], m['amount_total']))