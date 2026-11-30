import pickle, pandas as pd
z = pickle.load(open('acts.pkl','rb')); O = z['O']
mv = pd.DataFrame(pickle.load(open('live_moves.pkl','rb')))
L = pickle.load(open('live_lines.pkl','rb')); ln = pd.DataFrame(L['lines']); ac = pd.DataFrame(L['accs'])
for col in ['move_id','account_id','partner_id','company_id','journal_id']:
    ln[col+'_n'] = ln[col].map(lambda v: v[1] if v else None); ln[col] = ln[col].map(lambda v: v[0] if v else None)
ln = ln.merge(ac[['id','code','account_type']].rename(columns={'id':'account_id'}), on='account_id', how='left')
ln['mname'] = ln.move_id.map(dict(zip(mv.id, mv.name))); ln['date'] = pd.to_datetime(ln.date); ln['balance'] = ln.balance.round(2)
print(ln.account_type.value_counts().head(8))
cash = ln[ln.account_type.eq('asset_cash')]
# match each snapshot line
m = O[['oid','Account','Date','Journal','move','amt']].merge(cash, left_on=['move','Date'], right_on=['mname','date'], how='left')
m['amt_ok'] = (m.balance - m.amt).abs() <= 0.01
m['jr_ok'] = m.apply(lambda r: isinstance(r.journal_id_n, str) and str(r.Journal).lower()[:10] in r.journal_id_n.lower(), axis=1)
m['score'] = m.amt_ok*2 + m.jr_ok
best = m.sort_values('score', ascending=False).drop_duplicates('oid')
print('snapshot lines', len(O), 'amount+date+name matched', best.amt_ok.sum(), 'name+date only', (~best.amt_ok & best.id.notna()).sum(), 'not found', best.id.isna().sum())
grp = best[best.amt_ok].groupby(['Account','company_id_n','code','account_id_n']).size()
print(grp.to_string())
pickle.dump(dict(best=best, ln=ln, mv=mv), open('live_match.pkl','wb'))
