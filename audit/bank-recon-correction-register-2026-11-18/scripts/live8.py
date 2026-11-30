import pickle, pandas as pd
from pgre_ro import PGRE
pd.set_option('display.width', 230); pd.set_option('display.max_colwidth', 60)
c = PGRE()
meta = pickle.load(open('live_meta.pkl', 'rb'))
dr = meta['drafts']
dmv = c.call('account.move', 'read', sorted(set(dr.move_id)), fields=['id', 'name', 'ref', 'journal_id', 'company_id', 'create_uid', 'create_date', 'date', 'state'])
print('--- drafts'); [print(' ', m['id'], m['name'], m['ref'], m['journal_id'][1], m['company_id'][1], m['create_uid'][1], m['date']) for m in dmv]
p5 = c.call('account.move.line', 'search_read', [['account_id', '=', 4259], ['balance', '=', -4200]], fields=['move_id', 'date', 'parent_state', 'create_uid', 'create_date', 'name'])
print('--- PBR2_MSHQ -4,200 lines'); [print(' ', x['move_id'][1], x['date'], x['parent_state'], x['create_uid'][1], x['create_date']) for x in p5]
comp = {x['name']: x['id'] for x in c.call('res.company', 'search_read', [], fields=['name'])}
def states(pairs):
    out = {}
    by = {}
    for co, nm in pairs: by.setdefault(co, set()).add(nm)
    for co, names in by.items():
        cid = comp.get(co) or next((v for k, v in comp.items() if co and co.split(' (')[0] in k), None)
        names = sorted(names)
        for i in range(0, len(names), 300):
            dom = [['name', 'in', names[i:i + 300]]] + ([['company_id', '=', cid]] if cid else [])
            for m in c.call('account.move', 'search_read', dom, fields=['name', 'state', 'company_id'], context={'active_test': False}):
                out[(co, m['name'])] = m['state']
    return out
CONS = 'cons/consolidation file/'
bt = pd.read_csv(CONS + 'bank_transfer_lines.csv', encoding='utf-8-sig')
bt_pairs = [('PBR REAL ESTATE DEVELOPMENT LLC OPC', r.split()[0]) for r in bt.move_reference]
nb = []
ic = pd.read_csv(CONS + 'intercompany_missing_counterparts.csv', encoding='utf-8-sig'); nb += list(zip(ic.initiating_company, ic.initiating_move_reference))
for fn, col in [('sent_for_approval_bills.csv', 'bill_number'), ('future_dated_invoices.csv', 'invoice_number'), ('self_referential_ic.csv', 'move_reference'), ('internal_commission_payable.csv', 'move_reference')]:
    x = pd.read_csv(CONS + fn, encoding='utf-8-sig'); nb += list(zip(x.company, x[col]))
st = states(bt_pairs + nb)
print('clearing PCSH8 live states:', pd.Series([st.get(p, 'NOT FOUND') for p in bt_pairs]).value_counts().to_dict())
print('non-bank refs live states:', pd.Series([st.get(p, 'NOT FOUND') for p in nb]).value_counts().to_dict())
bills = pd.read_csv(CONS + 'sent_for_approval_bills.csv', encoding='utf-8-sig')
print('bills (3-Nov: sent for approval) now:', pd.Series([st.get((r.company, r.bill_number), 'NOT FOUND') for r in bills.itertuples()]).value_counts().to_dict())
pickle.dump(dict(drafts_mv=dmv, p5=p5, states=st, comp=comp), open('live_more.pkl', 'wb'))
