"""Read-only: every POSTED PGRE line on the bank / cash / escrow / retention accounts -> pickle (scratchpad).
Same query n8n will run incrementally (write_date > last sync)."""
import sys, datetime as dt, pandas as pd
from ro import call
OUT = sys.argv[1]
acc = call('account.account', 'search_read', [['account_type', '=', 'asset_cash']], fields=['id', 'name', 'company_ids'])
comp = {c['id']: c['name'] for c in call('res.company', 'search_read', [], fields=['name'])}
A = []
for a in acc:
    cid = a['company_ids'][0]
    code = call('account.account', 'read', [a['id']], fields=['code'], context={'allowed_company_ids': [cid]})[0]['code']
    A.append(dict(account_id=a['id'], code=code or '', account=a['name'], company_id=cid, company=comp[cid]))
A = pd.DataFrame(A)
F = ['id', 'move_id', 'date', 'journal_id', 'account_id', 'partner_id', 'name', 'ref', 'debit', 'credit', 'balance',
     'currency_id', 'amount_currency', 'matching_number', 'create_uid', 'write_date']
L = pd.DataFrame(call('account.move.line', 'search_read', [['account_id', 'in', A.account_id.tolist()], ['parent_state', '=', 'posted']],
                      fields=F, order='date, id', context={'active_test': False}))
for c in ['move_id', 'journal_id', 'account_id', 'partner_id', 'currency_id', 'create_uid']:
    L[c + '_n'] = L[c].map(lambda v: v[1] if v else ''); L[c] = L[c].map(lambda v: v[0] if v else None)
# counterpart = the other accounts on the same entry (what PG Funds calls "GL Group")
mv = L.move_id.unique().tolist(); cp = {}
for i in range(0, len(mv), 500):
    for r in call('account.move.line', 'search_read', [['move_id', 'in', mv[i:i + 500]]], fields=['move_id', 'account_id']):
        cp.setdefault(r['move_id'][0], []).append(r['account_id'])
L['counterpart'] = [', '.join(sorted({n for i, n in cp[m] if i != a})) for m, a in zip(L.move_id, L.account_id)]
L['synced_at'] = dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
A = A[A.account_id.isin(L.account_id)]
pd.to_pickle((A, L), OUT)
print(len(A), 'accounts', len(L), 'lines', L.date.min(), L.date.max(), 'moves', len(mv))
print(A.to_string())
