import re
import sys
sys.path.insert(0, r'C:\Parkgroup Data\odoo_mcp')
from sgc_target_read import connect, rpc

creds, uid, rid = connect()
db = creds['ODOO_DB']


def kw(model, method, args, kwargs=None):
    return rpc(creds['ODOO_URL'], 'object', 'execute_kw',
               [db, uid, creds['ODOO_API_KEY'], model, method, args, kwargs or {}], rid)


v = kw('ir.ui.view', 'search_read', [],
       {'domain': [['model', '=', 'account.move'], ['name', '=', 'account.move.form']],
        'fields': ['arch_db'], 'limit': 1})
arch = v[0]['arch_db']
i = arch.find('oe_invoice_outstanding_credits_debits')
print('=== the outstanding-credits node (installed arch) ===')
print(arch[max(0, i - 700): i + 700])