from ro import call
acc = call('account.account', 'search_read', ['|', '|', ['account_type', '=', 'asset_cash'], ['name', 'ilike', 'retention'], ['name', 'ilike', 'escrow']],
           fields=['id', 'code', 'name', 'account_type', 'company_ids'], context={'active_test': False})
comp = {c['id']: c['name'] for c in call('res.company', 'search_read', [], fields=['name'])}
for a in acc:
    n = call('account.move.line', 'search_count', [['account_id', '=', a['id']], ['parent_state', '=', 'posted']])
    if n: print(a['id'], a['code'], a['account_type'], '|', a['name'], '|', [comp.get(c, c) for c in a['company_ids']], n)
j = call('account.journal', 'search_read', [['type', 'in', ['bank', 'cash']]], fields=['id', 'code', 'name', 'default_account_id', 'company_id', 'bank_acc_number'])
print('--journals'); [print(x['id'], x['code'], x['name'], x['default_account_id'], x['company_id'][1], x.get('bank_acc_number')) for x in j]
