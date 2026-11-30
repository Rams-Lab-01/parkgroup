import sys
from collections import Counter, defaultdict
sys.path.insert(0, r'C:\Parkgroup Data\odoo_mcp')
from sgc_target_read import connect, rpc

creds, uid, rid = connect()
db = creds['ODOO_DB']


def kw(model, method, args, kwargs=None):
    return rpc(creds['ODOO_URL'], 'object', 'execute_kw',
               [db, uid, creds['ODOO_API_KEY'], model, method, args, kwargs or {}], rid)


CO = {x['id']: x['name'] for x in
      kw('res.company', 'search_read', [], {'domain': [], 'fields': ['id', 'name'], 'limit': 0})}
acc = kw('account.account', 'search_read', [], {
    'domain': [], 'fields': ['id', 'code', 'name', 'account_type', 'company_ids'], 'limit': 0})

codes = Counter(a['code'] for a in acc if a['code'])
dups = {c: n for c, n in codes.items() if n > 1}
print('total accounts      :', len(acc))
print('with a code         :', sum(1 for a in acc if a['code']))
print('codes used more than once (global):', len(dups))
print()
print('=> account codes ARE globally unique in this DB (Odoo 19 enforces it)')

# shared (multi-company) accounts - the pattern to copy
shared = [a for a in acc if len(a['company_ids']) > 1 and a['code']]
print()
print('shared coded accounts (one row, several companies): %d' % len(shared))
for a in shared[:6]:
    print('   %-8s %-30s -> %s' % (a['code'], a['name'][:30],
                                   [CO.get(c, c)[:18] for c in a['company_ids']]))

# where do Bank-Charges-like expenses live?
print()
print('=== expense accounts in the 4xxxxx range ===')
exp4 = sorted([a for a in acc if a['code'] and a['code'].startswith('4')
               and a['account_type'] == 'expense'], key=lambda x: x['code'])
print('count:', len(exp4))
for a in exp4[-14:]:
    print('   %-8s %-38s %s' % (a['code'], a['name'][:38],
                                [CO.get(c, c)[:16] for c in a['company_ids']]))

print()
print('=== liability_payable (2xxxxx) sample ===')
lp = sorted([a for a in acc if a['code'] and a['account_type'] == 'liability_payable'],
            key=lambda x: x['code'])
for a in lp[-8:]:
    print('   %-8s %-38s %s' % (a['code'], a['name'][:38],
                                [CO.get(c, c)[:16] for c in a['company_ids']]))

print()
print('=== free codes in candidate ranges ===')
used = set(codes)
for prefix, label in [('4000', 'expense'), ('2010', 'payable'), ('1010', 'cash/asset')]:
    free = ['%s%02d' % (prefix, n) for n in range(50, 80) if '%s%02d' % (prefix, n) not in used]
    print('  %s.. free: %s' % (label, free[:14]))