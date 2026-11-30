import sys, re
from collections import Counter
sys.path.insert(0, r'C:\Parkgroup Data\odoo_mcp')
from sgc_target_read import connect, rpc

creds, uid, rid = connect()
db = creds['ODOO_DB']


def kw(model, method, args, kwargs=None):
    return rpc(creds['ODOO_URL'], 'object', 'execute_kw',
               [db, uid, creds['ODOO_API_KEY'], model, method, args, kwargs or {}], rid)


rows = kw('pgre.sync.log', 'search_read', [], {
    'domain': [['action', '=', 'error'], ['dry_run', '=', False]],
    'fields': ['summary', 'payload'], 'limit': 40, 'order': 'id desc'})


def bucket(s):
    s = s or ''
    s = re.sub(r'#\d+', '#N', s)
    s = re.sub(r"[\"'][^\"']{25,}[\"']", "'...'", s)
    return s[:160]


print('=== error buckets (live run) ===')
for k, v in Counter(bucket(r['summary']) for r in rows).most_common(8):
    print('%4d x %s' % (v, k))
print()
print('=== first full payload ===')
if rows:
    print((rows[0]['payload'] or '')[:700])