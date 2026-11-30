import sys
sys.path.insert(0, r'C:\Parkgroup Data\odoo_mcp')
from sgc_target_read import connect, rpc
from collections import Counter

creds, uid, rid = connect()
db = creds['ODOO_DB']


def kw(model, method, args, kwargs=None):
    return rpc(creds['ODOO_URL'], 'object', 'execute_kw',
               [db, uid, creds['ODOO_API_KEY'], model, method, args, kwargs or {}], rid)


rows = kw('account.move', 'search_read', [], {
    'domain': [], 'fields': ['id', 'create_date', 'state', 'move_type',
                             'company_id', 'journal_id', 'ref'],
    'order': 'id desc', 'limit': 12})
print('=== newest account.move rows ===')
for r in rows:
    print(' id=%-6s created=%s %-8s %-12s co=%-42s j=%-24s ref=%s' % (
        r['id'], r['create_date'], r['state'], r['move_type'],
        (r['company_id'] or [0, '-'])[1][:42], (r['journal_id'] or [0, '-'])[1][:24],
        (r['ref'] or '-')[:26]))

print()
mx = kw('account.move', 'search_read', [], {
    'domain': [], 'fields': ['create_date'], 'order': 'create_date desc', 'limit': 1})
print('max create_date on account.move:', mx[0]['create_date'] if mx else None)
print('now (odoo):', kw('ir.cron', 'search_read', [], {
    'domain': [], 'fields': ['lastcall'], 'order': 'lastcall desc', 'limit': 1}))

print()
# how many moves carry our mirror marker ref pattern and are recent
for pref in ['[PHI]', '[PGI]', '[PRED]', '[PBR]', '[AIWA]', '[PRES]', '[PINV]']:
    n = kw('account.move', 'search_count',
           [[['ref', 'like', pref + ' %']]])
    print('  ref like %-8s : %s' % (pref + ' %', n))