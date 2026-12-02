"""Read-only: export every PGRE journal entry (any state), its posted lines and the payment -> entry map to a pickle.
usage: python pgre_export.py <out.pkl>   (uses ro.py from audit/pgre-funds-gsheet-2026-11-24/scripts)"""
import pickle, sys
sys.path.insert(0, r'C:\Parkgroup Data\audit\pgre-funds-gsheet-2026-11-24\scripts')
from ro import call
C = {'allowed_company_ids': [1, 2, 3, 4, 5, 6, 7], 'active_test': False}


def all_(model, dom, fields):
    out, off = [], 0
    while True:
        b = call(model, 'search_read', dom, fields, offset=off, limit=5000, order='id', context=C)
        out += b; off += len(b)
        if len(b) < 5000:
            return out


acc = {a['id']: a for a in all_('account.account', [], ['name', 'account_type'])}
moves = all_('account.move', [], ['name', 'ref', 'date', 'company_id', 'state', 'move_type', 'amount_total', 'journal_id'])
lines = all_('account.move.line', [('parent_state', '=', 'posted')], ['move_id', 'account_id', 'balance'])
pays = all_('account.payment', [], ['move_id', 'name', 'state'])
pickle.dump(dict(acc=acc, moves=moves, lines=lines, pays=pays), open(sys.argv[1], 'wb'))
print(len(acc), 'accounts', len(moves), 'moves', len(lines), 'posted lines', len(pays), 'payments')
