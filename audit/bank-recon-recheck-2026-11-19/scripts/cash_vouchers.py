"""Owner rule (cash): receipts validated by the custodian need nothing; payments need only the voucher signed by the
recipient, attached to the PGRE entry. No bank line is needed for cash.
Read-only: for every posted PGRE cash payment, list the attachments on its entry and whether the other side is a bank
account (a deposit / withdrawal is proven by that bank's statement line, not by a voucher).
Output evidence/cash_vouchers.pkl (one row per cash line).
"""
import sys, xmlrpc.client, pandas as pd
sys.path.insert(0, r'C:\Parkgroup Data\audit\bank-recon-correction-register-2026-11-18\scripts')
from pgre_draft import creds

READ = {'search_read', 'read', 'search_count'}
url, db, login, key = creds()
uid = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/common').authenticate(db, login, key, {})
M = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/object', allow_none=True)
def call(model, method, *a, **kw):
    assert method in READ, method
    return M.execute_kw(db, uid, key, model, method, list(a), kw)

E = r'C:\Parkgroup Data\audit\bank-recon-recheck-2026-11-19\evidence'
P = pd.read_pickle(E + r'\pgre_lines.pkl')
C = P[P.Account.str.startswith('Cash')].copy()
bank_acc = set(P[~P.Account.str.startswith('Cash')].account_id)
mids = sorted(C.move_id.unique().tolist())
att, other = {}, {}
for i in range(0, len(mids), 500):
    ch = mids[i:i + 500]
    for a in call('ir.attachment', 'search_read', [['res_model', '=', 'account.move'], ['res_id', 'in', ch]], fields=['res_id', 'name']):
        att.setdefault(a['res_id'], []).append(a['name'])
    for l in call('account.move.line', 'search_read', [['move_id', 'in', ch]], fields=['move_id', 'account_id']):
        other.setdefault(l['move_id'][0], set()).add(l['account_id'][1] if l['account_id'][0] in bank_acc else '')
C['attachments'] = C.move_id.map(lambda m: '; '.join(att.get(m, [])))
C['n_att'] = C.move_id.map(lambda m: len(att.get(m, [])))
C['bank_side'] = C.move_id.map(lambda m: ', '.join(sorted(x for x in other.get(m, set()) if x)))
C['kind'] = 'payment'
C.loc[C.balance > 0, 'kind'] = 'receipt'
C['status'] = 'OPEN - attach voucher signed by recipient'
C.loc[C.kind.eq('receipt'), 'status'] = 'OK - custodian validates'
C.loc[C.kind.eq('payment') & C.bank_side.ne(''), 'status'] = 'OK - transfer, proven by bank line'
C.loc[C.kind.eq('payment') & C.bank_side.eq('') & C.n_att.gt(0), 'status'] = 'OK - voucher attached'
C.to_pickle(E + r'\cash_vouchers.pkl')
print(C.groupby([C.date.dt.year, 'status']).balance.agg(['size', 'sum']).round(2).to_string())
