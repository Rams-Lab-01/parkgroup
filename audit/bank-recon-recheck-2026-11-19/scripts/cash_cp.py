"""Read-only: the other side of every cash entry (non-cash accounts on the same entry). A payment whose other side is
also group cash is an internal cash transfer (both sides in PGRE cash) and needs no voucher.
Adds 'cp' and that status to evidence/cash_vouchers.pkl; run after cash_vouchers.py."""
import sys, re, xmlrpc.client, collections, pandas as pd
sys.path.insert(0, r'C:\Parkgroup Data\audit\bank-recon-correction-register-2026-11-18\scripts')
from pgre_draft import creds          # credentials loader only (reads the owner's .env, prints nothing)

E = r'C:\Parkgroup Data\audit\bank-recon-recheck-2026-11-19\evidence'
url, db, login, key = creds()
uid = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/common').authenticate(db, login, key, {})
rpc = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/object', allow_none=True)
C = pd.read_pickle(E + r'\cash_vouchers.pkl')
cash_accts = set(C.account_id)
mids = sorted(set(C.move_id))
other = collections.defaultdict(set)
for i in range(0, len(mids), 300):
    for l in rpc.execute_kw(db, uid, key, 'account.move.line', 'search_read', [[('move_id', 'in', mids[i:i + 300])]],
                            {'fields': ['move_id', 'account_id']}):
        if l['account_id'][0] not in cash_accts: other[l['move_id'][0]].add(re.sub(r'^\d+\s+', '', l['account_id'][1]).strip())  # drop a leading account code only
C['cp'] = C.move_id.map(lambda m: ' | '.join(sorted(other.get(m, ()))) or '(cash only)')
C.loc[(C.kind == 'payment') & (C.cp == '(cash only)'), 'status'] = 'OK - internal cash transfer (both sides in PGRE cash)'
C.to_pickle(E + r'\cash_vouchers.pkl')
print(C.status.value_counts().to_dict())
