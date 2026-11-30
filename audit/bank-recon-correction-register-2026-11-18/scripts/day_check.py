"""Day-level duplicate test for the batch-1 drafts. Read only.
Per bank + date: statement charge/VAT lines vs PGRE posted charge amounts that day (charge + VAT parts of entries on that bank,
excluding month-end summary vouchers the register cancels) vs our drafts. If PGRE + drafts > statement, the drafts that
make up the excess are duplicates."""
import sys, pickle, re, collections, pandas as pd
FILE = sys.argv[1] if len(sys.argv) > 1 else 'batch1_preview.xlsx'; sys.argv = ['x', FILE]
import pgre_draft as P
c = P.Client(False)
B = pd.read_excel('batch1_preview.xlsx'); S = pickle.load(open('acts.pkl', 'rb'))['S']; G = pickle.load(open('live_meta.pkl', 'rb'))['G']
REG = pd.read_excel('test_v2.xlsx', sheet_name='REGISTER', header=3)
PAT = r'CHARGE|CHG|FEE|COMMISSION|SUBSCRIPTION|TELEX|\bVAT\b|VALUE ADDED'
B['bank'] = B.bank_account_id.str.strip('[]').astype(int); B['d'] = B.date.astype(str).str[:10]
accs = {}
def chg_accounts(cid):
    if cid not in accs:
        accs[cid] = [a['id'] for a in c.call('account.account', 'search_read', ['|', ('name', '=ilike', 'Bank Charges'), ('name', '=ilike', 'VAT Input'),
                                                                                ('company_ids', 'in', [cid])], fields=['id'])]
    return accs[cid]
def subset(vals, target):
    """indices of vals summing to target (cents), smallest set; DP over cents."""
    t = round(target * 100); best = {0: []}
    for i, v in enumerate(vals):
        v = round(v * 100)
        for s, idx in list(best.items()):
            n = s + v
            if n not in best or len(best[n]) > len(idx) + 1: best[n] = idx + [i]
    return best.get(t)
out = []; DUP = {}
for (bank, d), g in B.groupby(['bank', 'd']):
    bank = int(bank); cid = int(g.company_id.iloc[0]); grp = G[bank][0]
    s = S[(S.Account == grp) & (S.Date.dt.strftime('%Y-%m-%d') == d) & (S.amt.abs() < 1000) & S.Description.astype(str).str.contains(PAT, case=False, regex=True)]
    T = round(s.amt.sum(), 2)
    _bl = c.call('account.move.line', 'search_read', [('account_id', '=', bank), ('date', '=', d), ('parent_state', '=', 'posted')], fields=['move_id'])
    mids = list({l['move_id'][0] for l in _bl}); nbank = collections.Counter(l['move_id'][1].split(' ')[0] for l in _bl)
    ch = c.call('account.move.line', 'search_read', [('move_id', 'in', mids), ('account_id', 'in', chg_accounts(cid))], fields=['move_id', 'balance']) if mids else []
    per = collections.defaultdict(float)
    for l in ch: per[l['move_id'][1].split(' ')[0]] += -l['balance']
    # entries matched to statement lines that are NOT charge lines of this day belong elsewhere
    sday = S[(S.Account == grp) & (S.Date.dt.strftime('%Y-%m-%d') == d)]
    other = {n for r in S[(S.Account == grp) & ~S.index.isin(s.index)].matched_to for n in (r if isinstance(r, list) else [])}   # matched to a bank line on ANY date
    per = {k: round(v, 2) for k, v in per.items() if not (k in other and nbank[k] == 1)}   # a pure charge entry matched to another line
    K = round(sum(per.values()), 2)
    D = round(g.amount.sum(), 2)
    charges = [-a for a, x in zip(s.amt, s.Description.astype(str)) if not re.search(r'VAT|VALUE ADDED', x, re.I)]
    pair = {round(cv * 1.05, 2) for cv in charges} | {round(-T, 2)}
    reg_cancel = {k for k in per if (REG[REG.Account.eq(grp) & REG.Action.eq('CANCEL')]['Posted entry ref(s) in PGRE'].astype(str).str.split(', ').apply(lambda xs: k in xs)).any()}
    wrong_cancel = {k for k in reg_cancel if round(-per[k], 2) in pair}          # charge + 5% VAT in one line: correct, keep it
    stands = reg_cancel - wrong_cancel
    Kk = round(K - sum(per[k] for k in stands), 2)
    over = round(-(Kk + D - T), 2)
    dup_ids = []
    if abs(over) <= 0.011: case = 'A: correct' + (f' once the register cancels {", ".join(sorted(stands))}' if stands else '')
    elif over < 0: case = 'A: not duplicates (the rest of the day is in other register rows)' + (f'; needs cancel of {", ".join(sorted(stands))}' if stands else '')
    else:
        idx = subset(list(-g.amount), over)
        if idx is not None:
            dup_ids = list(g.register_id.iloc[idx])
            case = f'D: {len(idx)} draft(s) duplicate charges already in PGRE'
        else: case = f'E: CHECK BY HAND (statement {T}, PGRE kept {Kk}, drafts {D})'
    if wrong_cancel: case += f' | keep {", ".join(sorted(wrong_cancel))} (charge + VAT in one line) - register says cancel, that is wrong'
    for rid in g.register_id:
        DUP[rid] = dict(case=case[:1], dup=rid in dup_ids, dep=sorted(stands), keep=sorted(wrong_cancel), day_text=case,
                        pgre=', '.join(f'{k} ({v:,.2f})' for k, v in per.items()))
    out.append(dict(bank=G[bank][1], date=d, statement=T, pgre_posted=K, drafts=D, n_drafts=len(g), case=case,
                    duplicate_drafts=', '.join(dup_ids), pgre_entries=', '.join(f'{k} ({v:,.2f})' for k, v in per.items())))
M = pd.DataFrame(out); M.to_excel('batch1_day_check.xlsx', index=False); pickle.dump(DUP, open('batch1_dup.pkl', 'wb'))
print(M.case.str[:1].value_counts().to_dict(), '| duplicate drafts', sum(v['dup'] for v in DUP.values()),
      '| drafts that need a cancel first', sum(bool(v['dep']) and not v['dup'] for v in DUP.values()), '| register cancels to drop', len({k for v in DUP.values() for k in v['keep']}))
print(M[~M.case.str.startswith('A: correct') | M.case.str.contains('keep|cancel')][['bank', 'date', 'statement', 'pgre_posted', 'drafts', 'case']].to_string(index=False, max_colwidth=130))
