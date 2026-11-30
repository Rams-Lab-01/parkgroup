import sys
sys.path.insert(0, r'C:\Parkgroup Data\odoo_mcp')
from sgc_target_read import connect, rpc
from collections import Counter

creds, uid, rid = connect()
db = creds['ODOO_DB']


def kw(model, method, args, kwargs=None):
    return rpc(creds['ODOO_URL'], 'object', 'execute_kw',
               [db, uid, creds['ODOO_API_KEY'], model, method, args, kwargs or {}], rid)


# moves created by this run carry a recent create_date
rows = kw('account.move', 'search_read', [], {
    'domain': [['create_date', '>', '2026-10-08 08:00:00']],
    'fields': ['id', 'state', 'move_type', 'company_id', 'journal_id', 'ref', 'create_date'],
    'limit': 0})
print('moves created by the live run:', len(rows))
print('  by state    :', dict(Counter(r['state'] for r in rows)))
print('  by move_type:', dict(Counter(r['move_type'] for r in rows)))
print('  by company  :', dict(Counter((r['company_id'] or [0])[1] for r in rows)))
print()
d = [r for r in rows if r['state'] == 'draft']
print('DRAFT leftovers:', len(d))
for r in d[:5]:
    print('   id=%s %s co=%s journal=%s ref=%s' % (
        r['id'], r['move_type'], (r['company_id'] or [0])[1],
        (r['journal_id'] or [0])[1], r['ref']))

print()
pay = kw('account.payment', 'search_read', [], {
    'domain': [['create_date', '>', '2026-10-08 08:00:00']],
    'fields': ['id', 'state', 'company_id', 'journal_id', 'memo'], 'limit': 0})
print('payments created by the live run:', len(pay),
      '| by state:', dict(Counter(p['state'] for p in pay)))

print()
b = kw('pgre.sync.binding', 'search_read', [], {
    'domain': [['model', '=', 'account.move']],
    'fields': ['vps_id'], 'limit': 0})
print('move bindings total:', len(b))