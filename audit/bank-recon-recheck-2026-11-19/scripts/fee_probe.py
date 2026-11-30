"""Read-only probe: for the flagged fee duplicates on PBR1_UBL, the other side of each entry (MISC dup and the entry kept)."""
import sys, xmlrpc.client, pandas as pd
sys.path.insert(0, r'C:\Parkgroup Data\audit\bank-recon-correction-register-2026-11-18\scripts')
from pgre_draft import creds
url, db, login, key = creds()
uid = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/common').authenticate(db, login, key, {})
M = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/object', allow_none=True)
X = lambda m, meth, *a, **k: M.execute_kw(db, uid, key, m, meth, list(a), k)
names = sys.argv[1:]
mv = X('account.move', 'search_read', [['name', 'in', names]], fields=['name', 'date', 'ref', 'partner_id', 'move_type', 'journal_id'])
ids = [m['id'] for m in mv]
L = X('account.move.line', 'search_read', [['move_id', 'in', ids]], fields=['move_id', 'account_id', 'partner_id', 'name', 'balance', 'matching_number', 'full_reconcile_id'])
for m in sorted(mv, key=lambda m: m['date']):
    print(m['name'], m['date'], m['journal_id'][1], '| ref:', str(m['ref'])[:50], '| partner:', m['partner_id'] and m['partner_id'][1])
    for l in L:
        if l['move_id'][0] == m['id']:
            print('     ', l['account_id'][1][:40], l['balance'], '|', l['partner_id'] and l['partner_id'][1], '|', str(l['name'])[:40], '| match', l['matching_number'])
