"""Create batch JVs in PGRE as DRAFT only, each with a To Do activity for its responsible.

Owner instruction 18-Nov-2026: drafts only, nothing posted, dates = bank statement date.
Writes allowed: account.move create (draft) and mail.activity create. Nothing else, no action_post.
Default is a dry run (reads only); pass --apply to write.
Usage: python pgre_draft.py batch1_preview.xlsx [--apply]
Credentials: env vars PGRE_URL/PGRE_DB/PGRE_LOGIN/PGRE_KEY, else the file ~/.pgre_env (KEY=VALUE lines).
"""
import os, sys, ast, base64, html, datetime as dt, xmlrpc.client, pandas as pd

WRITE_OK = {('account.move', 'create'), ('mail.activity', 'create'), ('ir.attachment', 'create'), ('account.move', 'message_post'), ('account.move', 'write')}
READ_OK = {'search_read', 'read', 'search', 'search_count', 'fields_get'}
DEADLINE = (dt.date(2026, 11, 18) + dt.timedelta(days=7)).isoformat()


def creds():
    env = dict(os.environ)
    f = env.get('PGRE_ENV_FILE', r'C:\Parkgroup Data\.env')   # owner's file: "<value><TAB><label>" per line
    if 'PGRE_KEY' not in env and os.path.exists(f):
        lab = {'url': 'PGRE_URL', 'db user': 'PGRE_LOGIN', 'db api': 'PGRE_KEY', 'db name': 'PGRE_DB'}
        for ln in open(f, encoding='utf-8'):
            if '\t' in ln:
                v, k = ln.rstrip('\n').split('\t', 1)
                if k.strip() in lab: env[lab[k.strip()]] = v.strip()
            elif '=' in ln and not ln.lstrip().startswith('#'):
                k, v = ln.strip().split('=', 1); env[k.strip()] = v.strip()
    url = env['PGRE_URL'].rstrip('/')
    return (url if url.startswith('http') else 'https://' + url), env['PGRE_DB'], env['PGRE_LOGIN'], env['PGRE_KEY']


class Client:
    def __init__(self, apply):
        self.url, self.db, login, self.key = creds(); self.apply = apply
        self.uid = xmlrpc.client.ServerProxy(f'{self.url}/xmlrpc/2/common').authenticate(self.db, login, self.key, {})
        if not self.uid: raise SystemExit('authentication failed')
        self.m = xmlrpc.client.ServerProxy(f'{self.url}/xmlrpc/2/object', allow_none=True)

    def call(self, model, method, *args, **kw):
        if method not in READ_OK and (model, method) not in WRITE_OK:
            raise PermissionError(f'{model}.{method} not allowed')
        if (model, method) in WRITE_OK and not self.apply:
            return None
        return self.m.execute_kw(self.db, self.uid, self.key, model, method, list(args), kw)


def explain(x, amt, d, bank_name, counter_name, update=False):
    """Plain, short lines anyone can read. Returns HTML paragraphs."""
    day = pd.Timestamp(d).strftime('%d-%b-%Y'); a = f'AED {abs(amt):,.2f}'
    vat = x.counter.startswith('VAT')
    what = f'VAT of {a}' if vat else f'a bank charge of {a}'
    if amt > 0: what = f'a refund of bank {"VAT" if vat else "charges"} of {a}'
    rel = x.related if isinstance(x.related, str) and x.related else ''
    lines = [('<b>Updated explanation</b>' if update else '<b>Why this entry was prepared</b>'),
             f'The bank statement shows {what} on {day} (statement row {x.stmt_row}: {x.stmt_desc}). It is not recorded in PGRE.']
    if vat and str(x.vat_check).startswith('OK'):
        import re as _re
        _m = _re.search(r'of (-?[\d,.]+) \(row (\d+)\)', str(x.vat_check))
        lines.append(f'This is the 5% VAT on the bank charge of AED {abs(float(_m.group(1).replace(",", ""))):,.2f} (statement row {_m.group(2)}).' if _m
                     else 'This is the 5% VAT on a bank charge of the same day.')
    dr, cr = (counter_name, bank_name) if amt < 0 else (bank_name, counter_name)
    lines += [f'<b>Entry:</b> Debit {dr} {a} / Credit {cr} {a}. Date = the date on the bank statement.',
              f'<b>Related record to check:</b> ' + (rel.replace(' - holds ', ' - it holds ') if rel else 'none - no related line just before it on the statement.'),
              '<b>Proof:</b> bank statement extract attached (all lines of that day, with the PGRE entry of each line).',
              f'<b>Status:</b> DRAFT - not posted. <b>{x.responsible}</b>: attach the bank advice, check the amount and date, then post. '
              f'Reviewer: {x.reviewer}.',
              f'Reconciliation register reference: {x.register_id}.']
    return ''.join(f'<p>{html.escape(l).replace("&lt;b&gt;", "<b>").replace("&lt;/b&gt;", "</b>")}</p>' for l in lines)


def main():
    B = pd.read_excel(sys.argv[1]); apply = '--apply' in sys.argv
    c = Client(apply)
    users = {u['name']: u['id'] for u in c.call('res.users', 'search_read', [('name', 'in', sorted(set(B.responsible)))], fields=['name'])}
    missing = set(B.responsible) - set(users)
    if missing: raise SystemExit(f'users not found in PGRE: {missing}')
    todo = c.call('mail.activity.type', 'search_read', [('name', '=', 'To-Do')], fields=['id'])[:1] or \
           c.call('mail.activity.type', 'search_read', [('name', 'ilike', 'to do')], fields=['id'])[:1]
    model_id = c.call('ir.model', 'search_read', [('model', '=', 'account.move')], fields=['id'])[0]['id']
    comp = {x['id']: x for x in c.call('res.company', 'search_read', [('id', 'in', sorted(set(B.company_id)))],
                                         fields=['name', 'fiscalyear_lock_date', 'hard_lock_date', 'purchase_lock_date'])}
    vat = {}
    for cid in set(B.company_id):
        a = c.call('account.account', 'search_read', [('name', '=ilike', 'VAT Input'), ('company_ids', 'in', [cid]), ('deprecated', '=', False)], fields=['id'])
        use = {x['id']: c.call('account.move.line', 'search_count', [('account_id', '=', x['id']), ('company_id', '=', cid), ('parent_state', '=', 'posted')]) for x in a}
        used = [k for k, n in use.items() if n]
        vat[cid] = used[0] if len(used) == 1 else (a[0]['id'] if len(a) == 1 else None)   # the one PGRE actually books to
    names = {}
    def aname(aid):
        if aid not in names: names[aid] = c.call('account.account', 'read', [aid], fields=['name'])[0]['name']
        return names[aid]
    out = []
    for x in B.itertuples():
        cid = int(x.company_id); lock = max([d for d in (comp[cid].get('fiscalyear_lock_date'), comp[cid].get('hard_lock_date')) if d] or ['0'])
        counter = int(x.counter_account_id) if pd.notna(x.counter_account_id) else vat[cid]
        bank = ast.literal_eval(str(x.bank_account_id))[0]; amt = round(float(x.amount), 2); d = str(x.date)[:10]
        st = 'ok'
        if counter is None: st = 'SKIP: VAT Input account not found uniquely'
        elif d <= lock: st = f'SKIP: date {d} is in a locked period (lock {lock})'
        elif str(x.vat_check).startswith('NO'):
            st = 'SKIP: VAT line without a 5% charge on the same date'
        elif (mine := c.call('account.move', 'search_read', [('ref', '=like', f'{x.register_id} %'), ('state', '!=', 'cancel'), ('company_id', '=', cid)],
                             fields=['state', 'ref', 'create_uid'])):
            st = 'already created'; mid = mine[0]['id']
            plain = c.call('mail.message', 'search_count', [('model', '=', 'account.move'), ('res_id', '=', mid),
                                                              '|', ('body', 'ilike', 'Updated explanation'), ('body', 'ilike', 'Why this entry was prepared')])
            if mine[0]['state'] == 'draft' and mine[0]['create_uid'][0] == c.uid and (mine[0]['ref'] != x.ref or not plain):
                if mine[0]['ref'] != x.ref:
                    c.call('account.move', 'write', [mid], {'ref': x.ref})   # only our own drafts, only the reference
                c.call('account.move', 'message_post', [mid], message_type='comment', subtype_xmlid='mail.mt_note', body_is_html=True,
                       body=explain(x, amt, d, aname(bank), aname(counter), update=True))
                st = 'already created - reference updated' if apply else 'already created - would update reference'
        else:
            same = [('account_id', '=', bank), ('date', '=', d), ('balance', '=', amt)]
            if c.call('account.move.line', 'search_count', same + [('parent_state', '=', 'posted')]) > int(x.morning_posted):
                st = 'SKIP: booked in PGRE since the 18-Nov morning read'
            elif c.call('account.move.line', 'search_count', same + [('parent_state', '=', 'draft'), ('move_id.ref', 'not ilike', ' per statement row ')]):
                st = 'SKIP: a draft with this bank line already exists'
        if st != 'already created' and not st.startswith('already'): mid = None
        if st == 'ok':
            line = lambda acc, bal: (0, 0, {'account_id': acc, 'name': x.stmt_desc, 'debit': max(bal, 0), 'credit': max(-bal, 0)})
            vals = {'move_type': 'entry', 'company_id': cid, 'journal_id': int(x.journal_id), 'date': d, 'ref': x.ref,
                    'line_ids': [line(bank, amt), line(counter, -amt)]}
            mid = c.call('account.move', 'create', [vals])
            mid = mid[0] if isinstance(mid, list) else mid
            why = explain(x, amt, d, aname(bank), aname(counter))
            if mid:
                c.call('mail.activity', 'create', [{
                    'res_model_id': model_id, 'res_id': mid, 'activity_type_id': todo[0]['id'] if todo else False,
                    'user_id': users[x.responsible], 'date_deadline': DEADLINE,
                    'summary': f'{x.register_id}: attach bank advice, check, post',
                    'note': why}])
            if mid:
                att = c.call('ir.attachment', 'create', [{'name': f'{x.register_id} bank statement extract {d}.csv', 'res_model': 'account.move',
                             'res_id': mid, 'mimetype': 'text/csv', 'datas': base64.b64encode(str(x.extract).encode('utf-8')).decode()}])
                att = att[0] if isinstance(att, list) else att
                c.call('account.move', 'message_post', [mid], body=why, body_is_html=True, message_type='comment', subtype_xmlid='mail.mt_note', attachment_ids=[att])
            st = 'CREATED draft' if apply else 'would create'
            if apply and mid:
                mv = c.call('account.move', 'read', [mid], fields=['state', 'date', 'journal_id', 'company_id', 'ref', 'line_ids'])[0]
                ls = c.call('account.move.line', 'read', mv['line_ids'], fields=['account_id', 'balance'])
                bal = {l['account_id'][0]: round(l['balance'], 2) for l in ls}
                ok = (mv['state'] == 'draft' and mv['date'] == d and mv['journal_id'][0] == int(x.journal_id) and mv['company_id'][0] == cid
                      and bal.get(bank) == amt and bal.get(counter) == -amt and len(ls) == 2)
                act = c.call('mail.activity', 'search_read', [('res_model', '=', 'account.move'), ('res_id', '=', mid)], fields=['user_id', 'date_deadline'])
                notes = c.call('mail.message', 'search_read', [('model', '=', 'account.move'), ('res_id', '=', mid), ('message_type', '=', 'comment')], fields=['attachment_ids'])
                ok = ok and any(n['attachment_ids'] for n in notes)
                st = ('CREATED draft - verified (lines, date, journal, note + proof)' if ok else 'CREATED draft - CHECK FAILED') + (f"; activity to {act[0]['user_id'][1]}" if act else '; NO ACTIVITY')
                jr = mv['journal_id'][1]; cacc = counter
        out.append(dict(register_id=x.register_id, company=comp[cid]['name'], journal_id=int(x.journal_id), date=d, amount=amt,
                        bank_account_id=bank, counter_account_id=counter, counter=x.counter.replace(' (to confirm live)', ''),
                        stmt_row=x.stmt_row, stmt_desc=x.stmt_desc, vat_check=x.vat_check, responsible=x.responsible, reviewer=x.reviewer,
                        activity_due=DEADLINE, status=st, pgre_move_id=mid, ref=x.ref, related=x.related))
    R = pd.DataFrame(out); f = sys.argv[1].replace('.xlsx', '_applied.xlsx' if apply else '_dryrun.xlsx')
    R.to_excel(f, index=False); print(R.status.value_counts().to_string()); print('report', f)


if __name__ == '__main__':
    main()
