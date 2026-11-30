import pickle
from pgre_ro import PGRE
c = PGRE()
moves = pickle.load(open('live_moves.pkl','rb'))
ids = [m['id'] for m in moves]; lines = []
for i in range(0, len(ids), 400):
    lines += c.call('account.move.line', 'search_read', [['move_id', 'in', ids[i:i+400]]],
                    fields=['id','move_id','account_id','balance','partner_id','name','date','parent_state','company_id','journal_id','reconciled','matching_number'])
accs = c.call('account.account', 'search_read', [], fields=['id','code','name','account_type'], context={'active_test': False})
pickle.dump(dict(lines=lines, accs=accs), open('live_lines.pkl','wb'))
print('lines', len(lines), 'accounts', len(accs))
