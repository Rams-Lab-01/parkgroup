"""Read-only: company VAT numbers + where PGRE books input VAT (first/last date per company) and on which accounts."""
import sys, xmlrpc.client, pandas as pd
sys.path.insert(0, r'C:\Parkgroup Data\audit\bank-recon-correction-register-2026-11-18\scripts')
from pgre_draft import creds
url, db, login, key = creds()
uid = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/common').authenticate(db, login, key, {})
M = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/object', allow_none=True)
def call(model, method, *a, **kw):
    assert method in {'search_read', 'read', 'read_group', 'search_count'}
    return M.execute_kw(db, uid, key, model, method, list(a), kw)
for c in call('res.company', 'search_read', [], fields=['id', 'name', 'vat']): print('company', c['id'], c['name'], '| VAT no:', c['vat'])
acc = call('account.account', 'search_read', ['|', ('name', 'ilike', 'vat'), ('name', 'ilike', 'input tax')], fields=['id', 'code', 'name', 'company_ids', 'account_type'], context={'active_test': False})
ids = [a['id'] for a in acc]
L = pd.DataFrame(call('account.move.line', 'search_read', [['account_id', 'in', ids], ['parent_state', '=', 'posted']], fields=['account_id', 'company_id', 'date', 'balance', 'move_id']))
L['acc'] = L.account_id.map(lambda v: v[1]); L['co'] = L.company_id.map(lambda v: v[1]); L['date'] = pd.to_datetime(L.date)
print(L.groupby(['co', 'acc']).agg(n=('balance', 'size'), first=('date', 'min'), last=('date', 'max'), total=('balance', 'sum')).round(2).to_string())
L.to_pickle(r'C:\Parkgroup Data\audit\bank-recon-recheck-2026-11-19\evidence\vat_lines.pkl')
