import pickle, pandas as pd
from pgre_ro import PGRE
pd.set_option('display.width', 230); pd.set_option('display.max_colwidth', 60)
c = PGRE()
z = pickle.load(open('live_match.pkl','rb')); best, ln, mv = z['best'], z['ln'], z['mv']
O = pickle.load(open('acts.pkl','rb'))['O']
# 1) the 33 unmatched
nf = best[~best.amt_ok][['oid','Account','Date','move','amt']]
print('--- not found live (', len(nf), ')'); print(nf.head(40).to_string())
# 2) primary bank account ids per group
ok = best[best.amt_ok]
prim = ok.groupby(['Account','account_id']).size().reset_index(name='n').sort_values('n').drop_duplicates('Account', keep='last')
acc_ids = sorted(set(ok.account_id.dropna().astype(int)))
grpmap = ok.groupby('account_id').Account.agg(lambda s: s.value_counts().index[0]).to_dict()
# 3) live balances per account id, by state
rg = c.call('account.move.line', 'read_group', [['account_id', 'in', acc_ids], ['parent_state', 'in', ['posted','draft']]],
            ['balance:sum'], ['account_id', 'parent_state'], lazy=False)
lb = pd.DataFrame([{'account_id': r['account_id'][0], 'acc': r['account_id'][1], 'state': r['parent_state'], 'bal': r['balance'], 'n': r['__count']} for r in rg])
lb['group'] = lb.account_id.map(grpmap)
snap = O.groupby('Account').agg(gl=('amt','sum'), n=('amt','size'))
live = lb.groupby('group').agg(live_all=('bal','sum'), n_live=('n','sum'))
live_posted = lb[lb.state=='posted'].groupby('group').bal.sum().rename('live_posted')
cmp_ = snap.join(live).join(live_posted); cmp_['delta_all'] = (cmp_.live_all - cmp_.gl).round(2)
print('--- balances: snapshot GL vs live (posted+draft) on the same bank accounts'); print(cmp_.round(2).to_string())
# 4) lines on these accounts that are not in the snapshot
allines = []
for aid in acc_ids:
    allines += c.call('account.move.line', 'search_read', [['account_id', '=', aid], ['parent_state', 'in', ['posted','draft']]],
                      fields=['id','move_id','date','balance','parent_state','create_date','write_date','company_id','name'])
al = pd.DataFrame(allines); al['account_id'] = None
pickle.dump(dict(allines=allines, acc_ids=acc_ids, grpmap=grpmap, cmp=cmp_), open('live_bank.pkl','wb'))
known = set(ok.id.astype(int))
new = al[~al.id.isin(known)]
print('--- live bank lines not in the snapshot:', len(new), 'net', round(new.balance.sum(), 2))
new = new.assign(cd=pd.to_datetime(new.create_date))
print(new.cd.dt.date.value_counts().sort_index().tail(10).to_string())
