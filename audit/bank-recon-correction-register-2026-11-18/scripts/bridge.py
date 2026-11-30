import pickle, pandas as pd
z = pickle.load(open('acts.pkl','rb')); acts, S, O = z['acts'], z['S'], z['O']
def per_account(a):
    if a['kind'] == 'RECLASS':
        v = a['o_ids'][0]; s = a['s_ids'][0]
        return {O.loc[v,'Account']: -O.loc[v,'amt'], S.loc[s,'Account']: O.loc[v,'amt']}
    if a['kind'] == 'RECORD' and len(a['s_ids']) > 1:
        e = {}
        for i in a['s_ids']: e[S.loc[i,'Account']] = e.get(S.loc[i,'Account'], 0) + S.loc[i,'amt']
        return e
    return {a['acct']: a['effect']}
def _old(a):
    eff = {}
    def add(acc, x): eff[acc] = round(eff.get(acc, 0) + x, 2)
    k = a['kind']
    if k == 'REVERSE':
        for i in a['o_ids']: add(O.loc[i,'Account'], -O.loc[i,'amt'])
    elif k == 'RECORD':
        for i in a['s_ids']: add(S.loc[i,'Account'], S.loc[i,'amt'])
    elif k == 'RECLASS':
        v = a['o_ids'][0]; s = a['s_ids'][0]
        add(O.loc[v,'Account'], -O.loc[v,'amt']); add(S.loc[s,'Account'], O.loc[v,'amt'])
    elif k in ('AMEND','KEEP'):
        if a['o_ids'] or a['s_ids']:
            add(O.loc[a['o_ids'][0],'Account'] if a['o_ids'] else S.loc[a['s_ids'][0],'Account'],
                (S.loc[a['s_ids'],'amt'].sum() - O.loc[a['o_ids'],'amt'].sum()) if (a['o_ids'] and a['s_ids']) else 0)
    return eff
if __name__ == '__main__':
    tot = {}
    for a in acts:
        for acc, x in per_account(a).items(): tot[acc] = tot.get(acc, 0) + x
    # R1 rounding rows carry no ids; their effect is attached to the R1 statement account
    gl = O.groupby('Account')['amt'].sum(); close = S.sort_values(['Account']).groupby('Account').apply(lambda g: g['amt'].sum())
    leg = S[S.legacy].groupby('Account')['amt'].sum()
    rep = pd.DataFrame({'gl': gl, 'stmt_sum': close, 'effects': pd.Series(tot), 'legacy': leg}).fillna(0)
    rep['after'] = rep.gl + rep.effects
    rep['resid'] = (rep.stmt_sum - rep.after).round(2)
    print(rep.round(2).to_string())
