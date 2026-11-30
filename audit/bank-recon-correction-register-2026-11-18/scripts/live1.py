import pickle, pandas as pd
from pgre_ro import PGRE
c = PGRE()
f = c.call('account.move', 'fields_get', attributes=['type'])
print([k for k in f if 'revers' in k])
fl = c.call('account.move.line', 'fields_get', attributes=['type'])
print([k for k in ['account_id','balance','partner_id','move_id','date','parent_state','reconciled','name','company_id','journal_id','full_reconcile_id','matching_number'] if k in fl])
z = pickle.load(open('acts.pkl','rb')); O = z['O']
names = sorted(set(O.move.dropna()))
print('unique move names in snapshot', len(names))
moves = []
for i in range(0, len(names), 300):
    moves += c.call('account.move', 'search_read', [['name', 'in', names[i:i+300]]],
                    fields=['id','name','date','state','company_id','journal_id','ref','reversed_entry_id','reversal_move_ids','write_date','amount_total'],
                    context={'active_test': False})
print('moves found live', len(moves))
pickle.dump(moves, open('live_moves.pkl','wb'))
