"""Re-validate the batch-1 DRAFT entries in PGRE against the bank statement. Read only.
Per draft: still draft and unchanged, equals the statement row, proof attached and right, plain guidance note,
related references real and posted, and no posted PGRE entry already holding the same charge."""
import sys, re, ast, base64, pickle, collections, pandas as pd
FILE = sys.argv[1] if len(sys.argv) > 1 else 'batch1_preview.xlsx'; sys.argv = ['x', FILE]
import pgre_draft as P

c = P.Client(False)
B = pd.read_excel(sys.argv[-1] if sys.argv[-1].endswith('.xlsx') else 'batch1_preview.xlsx')
S = pickle.load(open('acts.pkl', 'rb'))['S']
ST = {(a, int(r)): (d.date(), round(m, 2), str(x)) for a, r, d, m, x in zip(S.Account, S.row, S.Date, S.amt, S.Description)}

mv = c.call('account.move', 'search_read', [('ref', 'ilike', ' per statement row '), ('create_uid', '=', c.uid)],
            fields=['id', 'ref', 'state', 'date', 'journal_id', 'company_id', 'line_ids', 'write_date', 'write_uid', 'create_date'])
by = {m['ref'].split(' ')[0]: m for m in mv}
ids = [m['id'] for m in mv]
lines = {l['id']: l for l in c.call('account.move.line', 'search_read', [('move_id', 'in', ids)], fields=['account_id', 'balance', 'name'])}
msgs = collections.defaultdict(list)
for n in c.call('mail.message', 'search_read', [('model', '=', 'account.move'), ('res_id', 'in', ids), ('message_type', '=', 'comment')],
                fields=['res_id', 'body', 'attachment_ids']):
    msgs[n['res_id']].append(n)
atts = collections.defaultdict(list)
for a in c.call('ir.attachment', 'search_read', [('res_model', '=', 'account.move'), ('res_id', 'in', ids)], fields=['res_id', 'name', 'datas']):
    atts[a['res_id']].append(a)
acts = {a['res_id']: a for a in c.call('mail.activity', 'search_read', [('res_model', '=', 'account.move'), ('res_id', 'in', ids)],
                                       fields=['res_id', 'user_id', 'date_deadline', 'note'])}

# related references: exist, posted, same company, and hold a bank line of the stated transaction
names = sorted({n.strip() for r in B.related.dropna() for n in r.split(' - ')[0].split(',') if '/' in n})
rel = {}
for k in range(0, len(names), 80):
    for m in c.call('account.move', 'search_read', [('name', 'in', names[k:k + 80])], fields=['name', 'state', 'company_id', 'date', 'ref']):
        rel.setdefault(m['name'], []).append(m)

rows = []
month_key = collections.defaultdict(list)
for x in B.itertuples():
    m = by.get(x.register_id); f = []
    bank = ast.literal_eval(str(x.bank_account_id))[0]; amt = round(float(x.amount), 2)
    sd, sa, sdesc = ST[(x.account, int(x.stmt_row))]
    if m is None:
        rows.append(dict(register_id=x.register_id, result='MISSING in PGRE')); continue
    ls = [lines[i] for i in m['line_ids']]; bal = {l['account_id'][0]: round(l['balance'], 2) for l in ls}
    # 1 entry itself
    if m['state'] != 'draft': f.append(f"state is {m['state']}")
    if m['date'] != str(sd): f.append(f"date {m['date']} <> statement {sd}")
    if sa != amt or bal.get(bank) != sa: f.append(f'bank amount {bal.get(bank)} <> statement {sa}')
    if len(ls) != 2 or round(sum(bal.values()), 2) != 0: f.append('not 2 balanced lines')
    if m['company_id'][0] != x.company_id or m['journal_id'][0] != x.journal_id: f.append('company/journal changed')
    if m['write_uid'][0] != c.uid: f.append(f"edited since by {m['write_uid'][1]}")
    # 2 proof
    proof = [a for a in atts[m['id']] if a['name'].startswith(x.register_id)]
    txt = base64.b64decode(proof[0]['datas']).decode('utf-8') if proof and proof[0]['datas'] else ''
    if not proof: f.append('no proof attached')
    elif f'{int(x.stmt_row)},{sd},' not in txt or f'{sa:.2f}' not in txt or 'NO - this draft' not in txt: f.append('proof does not show the statement row')
    # 3 guidance
    bodies = ' '.join(n['body'] for n in msgs[m['id']])
    plain = [n for n in msgs[m['id']] if 'Why this entry was prepared' in n['body'] or 'Updated explanation' in n['body']]
    if not plain: f.append('no plain guidance note')
    else:
        b = plain[-1]['body']
        for need in [f'statement row {int(x.stmt_row)}', x.register_id, x.responsible, x.reviewer, 'DRAFT', 'Related record to check']:
            if need not in b: f.append(f'note lacks "{need}"')
    mine_notes = [n for n in msgs[m['id']] if 'Why this entry was prepared' in n['body'] or 'explanation' in n['body'].lower() or 'Cancelled' in n['body'] or 'Important' in n['body']]
    if len(mine_notes) != 1: f.append(f'{len(mine_notes)} notes (want exactly 1)')
    if len(atts[m['id']]) != 1: f.append(f"{len(atts[m['id']])} attachments (want 1)")
    act = acts.get(m['id'])
    if not act or act['user_id'][1] != x.responsible: f.append('activity missing or wrong user')
    # 4 related reference
    r = x.related if isinstance(x.related, str) else ''
    rnames = [n.strip() for n in r.split(' - ')[0].split(',') if '/' in n]
    rcheck = 'none expected' if not rnames else ''
    for n in rnames:
        hit = [z for z in rel.get(n, []) if z['company_id'][0] == x.company_id]
        if not hit: f.append(f'related {n} not found in this company'); continue
        if hit[0]['state'] != 'posted': f.append(f"related {n} is {hit[0]['state']}")
        if n not in m['ref']: f.append(f'related {n} missing from Reference')
        # does it hold the transaction line it is said to hold?
        mm = re.search(r'row (\d+) \(.*, (-?[\d,]+\.\d\d)\)', r)
        if mm:
            want = float(mm.group(2).replace(',', ''))
            hold = c.call('account.move.line', 'search_count', [('move_id', '=', hit[0]['id']), ('account_id', '=', bank), ('balance', '=', want)])
            rcheck = f'{n}: posted, holds the {want:,.2f} line' if hold else f'{n}: posted, but no {want:,.2f} line on this bank'
            if not hold: f.append(f'related {n} does not hold the {want:,.2f} line')
    # 5 already booked elsewhere? same line now posted on this bank
    same = [('account_id', '=', bank), ('date', '=', str(sd)), ('balance', '=', sa), ('parent_state', '=', 'posted')]
    if c.call('account.move.line', 'search_count', same) > int(x.morning_posted): f.append('a posted line with this date+amount appeared since the morning read')
    month_key[(x.company_id, bank, str(sd)[:7], x.counter_account_id if pd.notna(x.counter_account_id) else 'VAT')].append(sa)
    rows.append(dict(register_id=x.register_id, pgre_id=m['id'], date=m['date'], amount=amt, statement=f'row {int(x.stmt_row)}: {sdesc}',
                     responsible=x.responsible, related_check=rcheck or '-', notes=len(msgs[m['id']]), proof=proof[0]['name'] if proof else '',
                     result='OK' if not f else 'ISSUE: ' + '; '.join(f)))
R = pd.DataFrame(rows)

# 5b month level: posted bank-charge / VAT lines already in PGRE on that bank+month vs the statement charges of that month
SD = S.assign(m=S.Date.dt.strftime('%Y-%m'))
CHG = r'CHARGE|CHG|FEE|COMMISSION|SUBSCRIPTION|TELEX'
mon = []
for (cid, bank, ym, cacc), amts in month_key.items():
    acc_name = next(k for k, v in pickle.load(open('live_meta.pkl', 'rb'))['G'].items() if k == bank)
    grp = pickle.load(open('live_meta.pkl', 'rb'))['G'][bank][0]
    s = SD[(SD.Account == grp) & (SD.m == ym)]
    pat = r'\bVAT\b|VALUE ADDED' if cacc == 'VAT' else CHG
    stmt_total = round(s[s.Description.astype(str).str.contains(pat, case=False, regex=True)].amt.sum(), 2)
    y, mo = map(int, ym.split('-')); end = f'{y + (mo == 12)}-{(mo % 12) + 1:02d}-01'
    moves = c.call('account.move.line', 'search_read', [('account_id', '=', bank), ('date', '>=', ym + '-01'), ('date', '<', end),
                                                         ('parent_state', '=', 'posted')], fields=['move_id'])
    mids = list({l['move_id'][0] for l in moves})
    cnt = c.call('account.account', 'search_read', [('name', '=ilike', 'VAT Input' if cacc == 'VAT' else 'Bank Charges'),
                                                    ('company_ids', 'in', [cid])], fields=['id'])
    cids = [a['id'] for a in cnt]
    pg = c.call('account.move.line', 'search_read', [('move_id', 'in', mids), ('account_id', 'in', cids)], fields=['balance']) if mids and cids else []
    pg_total = -round(sum(l['balance'] for l in pg), 2)   # expense debit = money out of bank
    drafts = round(sum(amts), 2)
    mon.append(dict(company_id=cid, bank_account_id=bank, month=ym, kind='VAT' if cacc == 'VAT' else 'charges',
                    statement_total=stmt_total, posted_in_pgre=pg_total, our_drafts=drafts, after_posting=round(pg_total + drafts, 2),
                    result='OK' if abs(pg_total + drafts) <= abs(stmt_total) + 0.01 else 'CHECK: PGRE + drafts exceed the statement'))
M = pd.DataFrame(mon).sort_values(['bank_account_id', 'month'])
with pd.ExcelWriter(FILE.replace('.xlsx', '_review.xlsx')) as w:
    R.to_excel(w, sheet_name='per draft', index=False); M.to_excel(w, sheet_name='per bank-month', index=False)
print('drafts reviewed', len(R), R.result.str[:5].value_counts().to_dict())
print(R[R.result != 'OK'].result.value_counts().head(15).to_string())
print('related refs:', R.related_check.str.split(':').str[1].str[:40].value_counts().to_dict())
print('bank-months', len(M), M.result.value_counts().to_dict())
print(M[M.result != 'OK'].to_string(index=False))
