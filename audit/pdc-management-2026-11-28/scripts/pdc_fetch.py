"""Read PGRE's PDC register (dp_post_dated_check) read-only and save it as JSON for pdc_import.py.
Prints counts only: the file holds customer data and stays on our machines.
    python pdc_fetch.py <out.json>"""
import collections
import json
import sys

sys.path.insert(0, r'C:\Parkgroup Data\audit\pgre-funds-gsheet-2026-11-24\scripts')
from ro import call  # noqa: E402  (read-only: asserts every method is a read)

m2o = lambda v: v[0] if v else None
B = call('dp.pdc.batch', 'search_read', [], fields=['name', 'company_id', 'currency_id', 'journal_id', 'partner_id',
                                                    'payment_type', 'state', 'memo', 'create_date'])
L = call('dp.pdc.cheque.line', 'search_read', [], fields=[
    'batch_id', 'company_id', 'currency_id', 'partner_id', 'payment_type', 'state', 'payment_state', 'amount',
    'bank_name', 'cheque_number', 'due_date', 'account_id', 'confirm_move_id', 'due_move_id', 'payment_id',
    'create_date'])
move_ids = sorted({m2o(l[k]) for l in L for k in ('confirm_move_id', 'due_move_id') if l[k]})
moves = {m['id']: m for m in call('account.move', 'read', move_ids, fields=['date', 'state'])} if move_ids else {}
journals = {j['id']: j for j in call('account.journal', 'read', sorted({m2o(b['journal_id']) for b in B if b['journal_id']}),
                                     fields=['name', 'type'])}
out = {
    'batches': [{**b, 'company_id': m2o(b['company_id']), 'company_name': b['company_id'] and b['company_id'][1],
                 'partner_name': b['partner_id'] and b['partner_id'][1], 'currency': b['currency_id'] and b['currency_id'][1],
                 'partner_id': m2o(b['partner_id']), 'journal': journals.get(m2o(b['journal_id']))} for b in B],
    'lines': [{**l, 'batch_id': m2o(l['batch_id']), 'company_id': m2o(l['company_id']),
               'company_name': l['company_id'] and l['company_id'][1], 'partner_name': l['partner_id'] and l['partner_id'][1],
               'currency': l['currency_id'] and l['currency_id'][1], 'partner_id': m2o(l['partner_id']),
               'account': l['account_id'] and l['account_id'][1],
               'confirm_move': moves.get(m2o(l['confirm_move_id'])), 'due_move': moves.get(m2o(l['due_move_id'])),
               'payment_id': m2o(l['payment_id'])} for l in L],
}
json.dump(out, open(sys.argv[1], 'w'), default=str)
print('batches', len(B), collections.Counter(b['state'] for b in B))
print('lines', len(L), collections.Counter((l['state'], l['payment_state'],
                                            (out['lines'][i]['confirm_move'] or {}).get('state'),
                                            (out['lines'][i]['due_move'] or {}).get('state')) for i, l in enumerate(L)))
print('lines without cheque number', sum(1 for l in L if not l['cheque_number']))
