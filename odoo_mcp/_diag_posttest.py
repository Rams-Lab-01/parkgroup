import sys
from collections import Counter
import re
sys.path.insert(0, r'C:\Parkgroup Data\odoo_mcp')
from sgc_target_read import connect, rpc

creds, uid, rid = connect()
db = creds['ODOO_DB']


def kw(model, method, args, kwargs=None):
    return rpc(creds['ODOO_URL'], 'object', 'execute_kw',
               [db, uid, creds['ODOO_API_KEY'], model, method, args, kwargs or {}], rid)


rows = kw('pgre.sync.log', 'search_read', [], {
    'domain': [['summary', 'like', '[POST-TEST]']],
    'fields': ['action', 'summary', 'payload'], 'limit': 0})
print('post-test report rows:', len(rows))


def kind(s):
    s = s or ''
    s = re.sub(r"'[^']{12,}'", "'...'", s)
    s = re.sub(r'\d{3,}', 'N', s)
    return s[:135]


print()
print('=== buckets ===')
for k, v in Counter(kind(r['summary'].replace('[POST-TEST] ', '')) for r in rows).most_common(12):
    print('%4d x %s' % (v, k))

print()
print('=== distinct error messages (why posting failed) ===')
errs = [r for r in rows if r['action'] == 'error']
seen = set()
for r in errs:
    p = r['payload'] or ''
    m = re.search(r'"error":\s*"(.*?)"[,}]', p)
    msg = (m.group(1) if m else p[:150])
    msg = re.sub(r'\d{3,}', 'N', msg)[:180]
    if msg in seen:
        continue
    seen.add(msg)
    print(' -', msg)
    if len(seen) >= 8:
        break

print()
print('=== parked reasons ===')
pk = [r for r in rows if r['action'] == 'conflict' and 'Parked' in (r['summary'] or '')]
for k, v in Counter(kind(r['summary']) for r in pk).most_common(10):
    print('%4d x %s' % (v, k))