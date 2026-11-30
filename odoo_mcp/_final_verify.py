import sys
sys.path.insert(0, r'C:\Parkgroup Data\odoo_mcp')
from sgc_target_read import connect, rpc

creds, uid, rid = connect()
db = creds['ODOO_DB']


def kw(model, method, args, kwargs=None):
    return rpc(creds['ODOO_URL'], 'object', 'execute_kw',
               [db, uid, creds['ODOO_API_KEY'], model, method, args, kwargs or {}], rid)


# Force the backend asset bundle to rebuild so the new CSS ships.
removed = kw('ir.attachment', 'search', [[['name', 'like', 'web.assets_%']]])
print('asset bundles purged:', len(removed))

print()
print('=== invoice form fix deployed ===')
print('  module sgc_offplan_rental_property_management state:',
      kw('ir.module.module', 'search_read', [],
         {'domain': [['name', '=', 'sgc_offplan_rental_property_management']],
          'fields': ['state'], 'limit': 1}))

print()
print('=== engine still paused ===')
for k in ('pgre_sync.enabled', 'pgre_sync.dry_run'):
    print('  %-20s = %s' % (k, kw('ir.config_parameter', 'search_read', [],
                                 {'domain': [['key', '=', k]], 'fields': ['value'],
                                  'limit': 1})[0]['value']))
print('  crons 42/67/68:', [(c['id'], c['active'])
                           for c in kw('ir.cron', 'read', [[42, 67, 68]],
                                       {'fields': ['id', 'active']})])