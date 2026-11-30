import re
import sys
sys.path.insert(0, r'C:\Parkgroup Data\odoo_mcp')
from sgc_target_read import connect, rpc

creds, uid, rid = connect()
db = creds['ODOO_DB']


def kw(model, method, args, kwargs=None):
    return rpc(creds['ODOO_URL'], 'object', 'execute_kw',
               [db, uid, creds['ODOO_API_KEY'], model, method, args, kwargs or {}], rid)


views = kw('ir.ui.view', 'search_read', [], {
    'domain': [['model', '=', 'account.move']],
    'fields': ['name', 'type', 'inherit_id', 'arch_db'], 'limit': 0})

print('account.move views:', len(views))
hits = []
for v in views:
    arch = v.get('arch_db') or ''
    if 'utstanding' in arch or 'redit note' in arch or 'credit_notes' in arch:
        hits.append(v)
print('views mentioning outstanding/credit notes:', len(hits))
for v in hits:
    print('  %-46s type=%-6s inherit=%s'
          % (v['name'][:46], v['type'], bool(v['inherit_id'])))

if hits:
    arch = hits[0].get('arch_db') or ''
    print()
    print('=== context around each match ===')
    for m in re.finditer(r'utstanding|redit note', arch):
        s = max(0, m.start() - 700)
        print('---')
        print(arch[s:m.start() + 500])
        print()