import sys
sys.path.insert(0, r'C:\Parkgroup Data\odoo_mcp')
from sgc_target_read import connect, rpc

creds, uid, rid = connect()
db = creds['ODOO_DB']


def kw(model, method, args, kwargs=None):
    return rpc(creds['ODOO_URL'], 'object', 'execute_kw',
               [db, uid, creds['ODOO_API_KEY'], model, method, args, kwargs or {}], rid)


CO = {x['id']: x['name'] for x in
      kw('res.company', 'search_read', [], {'domain': [], 'fields': ['id', 'name'], 'limit': 0})}
TARGET = 65  # PARK REAL ESTATE DEVELOPMENT LLC OPC
NAME = 'Cash Decca - PBR 1'
FIELDS = ['id', 'code', 'name', 'company_ids']

print('account_id for PRED =', TARGET, CO[TARGET])
print()
variants = {
    "('company_ids','in', company.id)   <- what the code does":
        [['name', '=', NAME], ['company_ids', 'in', TARGET]],
    "('company_ids','in', [company.id])":
        [['name', '=', NAME], ['company_ids', 'in', [TARGET]]],
    "('company_ids','=', company.id)":
        [['name', '=', NAME], ['company_ids', '=', TARGET]],
}
for label, dom in variants.items():
    try:
        r = kw('account.account', 'search_read', [],
               {'domain': dom, 'fields': FIELDS, 'limit': 5})
        print('%-56s -> %d hit(s)' % (label, len(r)))
        for x in r:
            print('        code=%-8s name=%-24s companies=%s'
                  % (x['code'] or '(none)', x['name'][:24], [CO.get(c, c) for c in x['company_ids']]))
    except SystemExit as e:
        print('%-56s -> ERROR %s' % (label, e))
print()
print('all accounts with that name, no company filter:')
for x in kw('account.account', 'search_read', [],
            {'domain': [['name', '=', NAME]], 'fields': FIELDS, 'limit': 20}):
    print('   code=%-8s %-22s %s' % (x['code'] or '(none)', x['name'][:22],
                                     [CO.get(c, c) for c in x['company_ids']]))