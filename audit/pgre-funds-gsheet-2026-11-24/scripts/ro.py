"""Read-only PGRE access for this engagement (credentials from the owner's .env, never printed)."""
import sys, xmlrpc.client
sys.path.insert(0, r'C:\Parkgroup Data\audit\bank-recon-correction-register-2026-11-18\scripts')
from pgre_draft import creds
READ = {'search_read', 'read', 'search_count', 'fields_get', 'read_group'}
url, db, login, key = creds()
uid = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/common').authenticate(db, login, key, {})
_M = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/object', allow_none=True)
def call(model, method, *a, **kw):
    assert method in READ, method          # never writes to PGRE
    return _M.execute_kw(db, uid, key, model, method, list(a), kw)
