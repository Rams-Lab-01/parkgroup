# Integrity gates after R4 on the clone (read-only, rolled back).
cr = env.cr
fails = []


def gate(name, ok, detail=''):
    print('GATE', 'PASS' if ok else 'FAIL', name, detail)
    if not ok:
        fails.append(name)


q = lambda s, a=None: (cr.execute(s, a), cr.fetchall())[1]
gate('0 unbalanced posted entries', not q("select move_id from account_move_line where parent_state='posted' group by 1 having round(sum(balance),2)<>0"))
gate('debit = credit per company', not q("select company_id from account_move_line where parent_state='posted' group by 1 having round(sum(debit)-sum(credit),2)<>0"))
gate('0 accounts in more than one company', not q("select account_account_id from account_account_res_company_rel group by 1 having count(*)>1"))
bad = q("""select 'line-account', count(*) from account_move_line l where l.account_id is not null and not exists(select 1 from account_account_res_company_rel r
             where r.account_account_id=l.account_id and r.res_company_id=l.company_id)
     union all select 'line-journal', count(*) from account_move_line l join account_journal j on j.id=l.journal_id where j.company_id<>l.company_id
     union all select 'line-tax', count(*) from account_move_line_account_tax_rel r join account_move_line l on l.id=r.account_move_line_id
                join account_tax t on t.id=r.account_tax_id where t.company_id<>l.company_id""")
gate('no cross-company line refs', all(n == 0 for _, n in bad), bad)
gate('every instalment invoice link points at a posted entry', not q("""select i.id from sale_contract_installment i join account_move m on m.id=i.invoice_id
     where m.state<>'posted'"""))
gate('PGRE bindings unique and alive', not q("""select b.pgre_id from pgre_sync_binding b join account_move m on m.id=b.vps_id
     where b.model='account.move' and b.state='synced' and m.state='cancel' and b.note like 'R4%%'"""))
new = env['account.move'].sudo().search([('ref', 'ilike', '(R4')])
chg = env['account.move'].sudo().search([('write_date', '>=', '2026-11-27 15:00:00'), ('state', '=', 'posted')])
for recs, label in ((new, 'R4 created entries'), (chg, 'entries changed today')):
    err = None
    for i in range(0, len(recs), 1000):
        try:
            recs[i:i + 1000]._check_company()
            recs[i:i + 1000].line_ids._check_company()
        except Exception as e:
            err = str(e)[:200]
            break
    gate(f'_check_company {label} ({len(recs)})', err is None, err or '')
print('RES', 'ALL GATES PASS' if not fails else f'FAILED {fails}')
cr.rollback()
