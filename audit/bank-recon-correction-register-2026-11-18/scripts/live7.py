import pandas as pd
from pgre_ro import PGRE
pd.set_option('display.width', 220); pd.set_option('display.max_colwidth', 60)
c = PGRE()
r = c.call('account.move.line', 'search_read', [['account_id', '=', 4650], ['move_id.name', 'like', 'MISC/'], ['date', '>=', '2024-06-01']],
           fields=['move_id', 'date', 'balance', 'parent_state', 'name'], context={'active_test': False})
x = pd.DataFrame(r); x['move'] = x.move_id.map(lambda v: v[1][:70])
x = x[x.move.str.contains('Revers|Installment|Collection|collection|Payment Received|Adjusting', case=False)]
print(x.groupby([pd.to_datetime(x.date).dt.year, 'parent_state']).balance.agg(['count', 'sum']).round(2).to_string())
print(x[x.move.str.contains('Revers|Adjusting')][['date', 'move', 'balance', 'parent_state']].to_string())
