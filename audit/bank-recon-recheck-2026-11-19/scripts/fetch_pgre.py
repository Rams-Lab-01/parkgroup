"""Read-only: every POSTED PGRE line on the 14 bank / escrow / retention / cash GL accounts, read live now.

The account ids come from the PGRE line ids the register cites (so the scope is exactly the register's).
Only read methods are callable. Output evidence/pgre_lines.pkl + evidence/pgre_cancelled.pkl.
"""
import sys, re, datetime as dt, xmlrpc.client, pandas as pd
sys.path.insert(0, r'C:\Parkgroup Data\audit\bank-recon-correction-register-2026-11-18\scripts')
from pgre_draft import creds          # credentials loader only (reads the owner's .env, prints nothing)

READ = {'search_read', 'read', 'search_count'}
url, db, login, key = creds()
uid = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/common').authenticate(db, login, key, {})
M = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/object', allow_none=True)
def call(model, method, *a, **kw):
    assert method in READ, method
    return M.execute_kw(db, uid, key, model, method, list(a), kw)

E = r'C:\Parkgroup Data\audit\bank-recon-recheck-2026-11-19\evidence'
R = pd.read_pickle(E + r'\reg.pkl')
ids = sorted({int(x) for v in R['PGRE line id(s)'].dropna().astype(str) for x in re.findall(r'\d+', v)})
acc, line_acc = {}, {}
for i in range(0, len(ids), 1000):
    for l in call('account.move.line', 'read', ids[i:i + 1000], fields=['account_id', 'company_id']):
        acc[l['account_id'][0]] = (l['account_id'][1], l['company_id'][1]); line_acc[l['id']] = l['account_id'][0]
# GL account -> register account label: majority vote over the register rows citing its lines
votes = {}
for a_lab, v in zip(R['Account'], R['PGRE line id(s)']):
    for x in re.findall(r'\d+', str(v)) if pd.notna(v) else []:
        if int(x) in line_acc:
            votes.setdefault(line_acc[int(x)], {}).setdefault(a_lab, 0); votes[line_acc[int(x)]][a_lab] += 1
lab = {a: max(v, key=v.get) for a, v in votes.items()}
print('GL accounts in scope:'); [print(' ', a, acc[a], '->', lab.get(a)) for a in sorted(acc)]

F = ['id', 'move_id', 'date', 'balance', 'parent_state', 'account_id', 'partner_id', 'journal_id', 'company_id', 'name', 'ref',
     'write_uid', 'write_date', 'create_uid', 'create_date']
L = []
for st in ('posted', 'cancel', 'draft'):
    L += call('account.move.line', 'search_read', [['account_id', 'in', list(acc)], ['parent_state', '=', st]], fields=F)
L = pd.DataFrame(L)
for c in ['move_id', 'account_id', 'partner_id', 'journal_id', 'company_id', 'write_uid', 'create_uid']:
    L[c + '_n'] = L[c].map(lambda v: v[1] if v else None); L[c] = L[c].map(lambda v: v[0] if v else None)
L['Account'] = L.account_id.map(lab)
L['date'] = pd.to_datetime(L.date); L['balance'] = L.balance.round(2)
L['move'] = L.move_id_n.str.extract(r'^(\S+)')[0]
L['read_at'] = dt.datetime.now().isoformat(timespec='seconds')
L[L.parent_state == 'posted'].to_pickle(E + r'\pgre_lines.pkl')
L[L.parent_state == 'cancel'].to_pickle(E + r'\pgre_cancelled.pkl')
L[L.parent_state == 'draft'].to_pickle(E + r'\pgre_drafts.pkl')
P = L[L.parent_state == 'posted']
print('posted lines', len(P), 'cancelled lines', int((L.parent_state == 'cancel').sum()))
print(P.groupby('Account').balance.agg(['size', 'sum']).round(2).to_string())
