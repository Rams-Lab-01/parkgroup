import sys
sys.path.insert(0, r'C:\Parkgroup Data\odoo_mcp')
from sgc_target_read import connect, rpc
from collections import Counter

creds, uid, rid = connect()
db = creds['ODOO_DB']


def kw(model, method, args, kwargs=None):
    return rpc(creds['ODOO_URL'], 'object', 'execute_kw',
               [db, uid, creds['ODOO_API_KEY'], model, method, args, kwargs or {}], rid)


# anything created after the restore, i.e. leaked by the crashed RPC post-test
rows = kw('account.move', 'search_read', [], {
    'domain': [['create_date', '>=', '2026-10-08 06:45:00']],
    'fields': ['id', 'name', 'state', 'move_type', 'company_id', 'journal_id',
               'ref', 'create_date', 'create_uid'], 'limit': 0})
print('moves created after the restore:', len(rows))
for r in rows:
    print('  id=%-6s %-8s %-9s %-40s j=%-22s created=%s by=%s' % (
        r['id'], (r['state'] or '')[:8], r['move_type'],
        (r['company_id'] or [0, '-'])[1][:40],
        (r['journal_id'] or [0, '-'])[1][:22],
        r['create_date'], (r['create_uid'] or [0, '-'])[1]))

pays = kw('account.payment', 'search_read', [], {
    'domain': [['create_date', '>=', '2026-10-08 06:45:00']],
    'fields': ['id', 'name', 'state', 'memo', 'create_date'], 'limit': 0})
print()
print('payments created after the restore:', len(pays))
for p in pays:
    print('  id=%-6s %-8s %-30s created=%s' % (p['id'], p['state'], (p['memo'] or '')[:30], p['create_date']))

# are they bound to pgre ids (i.e. ours) or user activity?
b = kw('pgre.sync.binding', 'search_read', [], {
    'domain': [['model', '=', 'account.move'], ['vps_id', 'in', [r['id'] for r in rows]]],
    'fields': ['pgre_id', 'vps_id'], 'limit': 0})
print()
print('of those, bound to a pgre id:', len(b), '->', [(x['pgre_id'], x['vps_id']) for x in b][:20])