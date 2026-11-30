import pickle, pandas as pd
from pgre_ro import PGRE
pd.set_option('display.width', 240); pd.set_option('display.max_colwidth', 70)
c = PGRE()
z = pickle.load(open('live_match.pkl','rb')); best = z['best']
b = pickle.load(open('live_bank.pkl','rb')); acc_ids = b['acc_ids']; grpmap = b['grpmap']
ok = best[best.amt_ok]; snap_ids = sorted(set(ok.id.astype(int)))
# snapshot lines as they are now (incl. cancelled)
now = []
for i in range(0, len(snap_ids), 500):
    now += c.call('account.move.line', 'search_read', [['id', 'in', snap_ids[i:i+500]]],
                  fields=['id','move_id','parent_state','balance','write_date','write_uid','account_id'], context={'active_test': False})
nw = pd.DataFrame(now)
gone = set(snap_ids) - set(nw.id)
nw['wd'] = pd.to_datetime(nw.write_date)
chg = nw[(nw.parent_state != 'posted') | (nw.wd >= '2026-11-17')]
print('snapshot lines deleted since:', len(gone), '| now cancelled/draft:', (nw.parent_state != 'posted').sum(), '| edited on/after 17-Nov:', (nw.wd >= '2026-11-17').sum())
print(nw.parent_state.value_counts().to_string())
# all bank lines on mapped accounts created on/after 17-Nov (incl cancelled)
newl = c.call('account.move.line', 'search_read', [['account_id', 'in', acc_ids], ['create_date', '>=', '2026-11-17 00:00:00']],
              fields=['id','move_id','date','balance','parent_state','create_date','create_uid','account_id','company_id','name'], context={'active_test': False})
nl = pd.DataFrame(newl)
for col in ['move_id','account_id','company_id','create_uid']: nl[col] = nl[col].map(lambda v: v[1] if v else None)
print('--- bank lines created since 17-Nov:', len(nl))
print(nl.groupby(['account_id','parent_state']).balance.agg(['count','sum']).round(2).to_string())
print(nl.sort_values('balance', key=abs, ascending=False)[['create_date','create_uid','account_id','move_id','date','balance','parent_state']].head(25).to_string())
pickle.dump(dict(nw=nw, gone=gone, nl=nl), open('live_changes.pkl','wb'))
