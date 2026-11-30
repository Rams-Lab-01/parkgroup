"""Per bank-month: statement charges+VAT vs PGRE charges+VAT (posted), the monthly charge vouchers and their register action, our drafts.
Read only. Output batch1_month_check.xlsx + DEP {register_id: [voucher names that must be cancelled with it]}."""
import sys, pickle, collections, pandas as pd
sys.argv = ['x', 'batch1_preview.xlsx']
import pgre_draft as P
c = P.Client(False)
B = pd.read_excel('batch1_preview.xlsx'); S = pickle.load(open('acts.pkl', 'rb'))['S']; G = pickle.load(open('live_meta.pkl', 'rb'))['G']
REG = pd.read_excel('test_v2.xlsx', sheet_name='REGISTER', header=3)
PAT = r'CHARGE|CHG|FEE|COMMISSION|SUBSCRIPTION|TELEX|\bVAT\b|VALUE ADDED'
B['bank'] = B.bank_account_id.str.strip('[]').astype(int); B['ym'] = B.date.astype(str).str[:7]
out = []; DEP = {}
for (bank, ym), d in B.groupby(['bank', 'ym']):
    bank = int(bank)
    cid = int(d.company_id.iloc[0]); grp = G[bank][0]
    y, mo = map(int, ym.split('-')); end = f'{y + (mo == 12)}-{(mo % 12) + 1:02d}-01'
    s = S[(S.Account == grp) & (S.Date.dt.strftime('%Y-%m') == ym) & S.Description.astype(str).str.contains(PAT, case=False, regex=True) & (S.amt.abs() < 1000)]
    acc = [a['id'] for a in c.call('account.account', 'search_read', ['|', ('name', '=ilike', 'Bank Charges'), ('name', '=ilike', 'VAT Input'),
                                                                     ('company_ids', 'in', [cid])], fields=['id'])]
    bl = c.call('account.move.line', 'search_read', [('account_id', '=', bank), ('date', '>=', ym + '-01'), ('date', '<', end), ('parent_state', '=', 'posted')],
                fields=['move_id', 'balance'])
    mids = list({l['move_id'][0] for l in bl})
    ch = c.call('account.move.line', 'search_read', [('move_id', 'in', mids), ('account_id', 'in', acc)], fields=['move_id', 'balance']) if mids else []
    per_move = collections.defaultdict(float)
    for l in ch: per_move[l['move_id'][1].split(' ')[0]] += -l['balance']
    # what the register does with each of those moves
    to_cancel = []; kept = []
    for mv, v in per_move.items():
        r = REG[REG['Posted entry ref(s) in PGRE'].astype(str).str.split(', ').apply(lambda xs: mv in xs) & REG.Account.eq(grp)]
        acts = set(r.Action)
        (to_cancel if 'CANCEL' in acts else kept).append((mv, round(v, 2)))
    stmt = round(s.amt.sum(), 2); pg = round(sum(per_move.values()), 2); dr = round(d.amount.sum(), 2)
    canc = round(sum(v for _, v in to_cancel), 2)
    after = round(pg - canc + dr, 2)
    big = [(mv, v) for mv, v in to_cancel if abs(v) >= 20]          # monthly charge vouchers, not single 1.05 duplicates
    res = 'OK' if abs(after - stmt) <= 1.0 else ('OVER' if abs(after) > abs(stmt) else 'UNDER')
    for rid in d.register_id: DEP[rid] = [mv for mv, _ in big]
    out.append(dict(bank=G[bank][1], month=ym, statement_charges_vat=stmt, pgre_posted_charges_vat=pg,
                    register_cancels=', '.join(f'{m} ({v:,.2f})' for m, v in to_cancel), cancel_total=canc, our_drafts=len(d), drafts_total=dr,
                    pgre_after_plan=after, difference=round(after - stmt, 2), result=res, monthly_vouchers_to_cancel_first=', '.join(m for m, _ in big)))
M = pd.DataFrame(out)
M.to_excel('batch1_month_check.xlsx', index=False); pickle.dump(DEP, open('batch1_dep.pkl', 'wb'))
print(M.result.value_counts().to_dict()); print('drafts depending on a monthly voucher being cancelled:', sum(1 for v in DEP.values() if v))
print(M[M.result != 'OK'][['bank', 'month', 'statement_charges_vat', 'pgre_posted_charges_vat', 'cancel_total', 'drafts_total', 'pgre_after_plan', 'difference', 'register_cancels']].to_string(index=False))
print(M[M.monthly_vouchers_to_cancel_first != ''][['bank', 'month', 'monthly_vouchers_to_cancel_first', 'result']].to_string(index=False))
