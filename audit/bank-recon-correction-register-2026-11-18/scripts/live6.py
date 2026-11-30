import pickle, pandas as pd
pd.set_option('display.width', 240); pd.set_option('display.max_colwidth', 60)
z = pickle.load(open('live_match.pkl','rb')); best = z['best']
ch = pickle.load(open('live_changes.pkl','rb')); nw = ch['nw']
A = pickle.load(open('acts.pkl','rb')); acts = A['acts']; O = A['O']
act_of = {}
for a in acts:
    for i in a['o_ids']: act_of[i] = (a['kind'], a['conf'], a['rule'])
ok = best[best.amt_ok][['oid','Account','move','amt','id']].copy(); ok['id'] = ok.id.astype(int)
x = ok.merge(nw[['id','parent_state','wd','write_uid','balance']], on='id')
x['wu'] = x.write_uid.map(lambda v: v[1] if v else None)
x['act'] = x.oid.map(lambda i: act_of.get(i, ('MATCHED-TO-BANK', '', ''))[0])
x['rule'] = x.oid.map(lambda i: act_of.get(i, ('', '', ''))[2])
x['bal_changed'] = (x.balance.round(2) - x.amt).abs() > 0.01
canc = x[x.parent_state == 'cancel']
print('--- cancelled since snapshot, by account and by what the register proposed')
print(canc.groupby(['Account', 'act']).amt.agg(['count', 'sum']).round(2).to_string())
print('who/when:', canc.groupby([canc.wu, canc.wd.dt.date]).size().to_string())
ed = x[(x.parent_state == 'posted') & x.bal_changed]
print('--- still posted but amount changed:', len(ed)); print(ed[['Account','move','amt','balance','act','wu']].head(20).to_string())
print('--- register REVERSE rows now cancelled in PGRE:', ((x.act=='REVERSE') & (x.parent_state=='cancel')).sum(), 'of', (x.act=='REVERSE').sum())
print('--- bank-matched (keep) lines now cancelled:', ((x.act=='MATCHED-TO-BANK') & (x.parent_state=='cancel')).sum())
print(canc[canc.act=='MATCHED-TO-BANK'][['Account','move','amt','wu','wd']].head(15).to_string())
pickle.dump(x, open('live_status.pkl','wb'))
