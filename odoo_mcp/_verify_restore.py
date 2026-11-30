import sys
sys.path.insert(0, r'C:\Parkgroup Data\odoo_mcp')
from sgc_target_read import connect, rpc
from collections import Counter

creds, uid, rid = connect()
db = creds['ODOO_DB']


def kw(model, method, args, kwargs=None):
    return rpc(creds['ODOO_URL'], 'object', 'execute_kw',
               [db, uid, creds['ODOO_API_KEY'], model, method, args, kwargs or {}], rid)


print('=== post-restore verification ===')
base = eval(open(r'C:\Parkgroup Data\_baseline.txt').read())
now = {
    'moves': kw('account.move', 'search_count', [[]]),
    'payments': kw('account.payment', 'search_count', [[]]),
    'partners': kw('res.partner', 'search_count', [[]]),
    'bindings': kw('pgre.sync.binding', 'search_count', [[]]),
    'move_lines': kw('account.move.line', 'search_count', [[]]),
}
print('%-12s %8s %8s %8s  %s' % ('metric', 'baseline', 'now', 'delta', 'ok'))
for k in base:
    ok = 'YES' if now[k] == base[k] else 'NO'
    print('%-12s %8s %8s %+8s  %s' % (k, base[k], now[k], now[k] - base[k], ok))

print()
bad = kw('account.move', 'search_count', [[['create_date', '=', '2026-10-08 06:12:02']]])
print('leftover moves from the bad run :', bad, '(must be 0)')
badp = kw('account.payment', 'search_count', [[['create_date', '=', '2026-10-08 06:12:02']]])
print('leftover payments from bad run  :', badp, '(must be 0)')

print()
print('=== preserved work (must still be present) ===')
print('journals total            :', kw('account.journal', 'search_count', [[]]))
print('journal bindings          :',
      kw('pgre.sync.binding', 'search_count', [[['model', '=', 'account.journal']]]))
print('company bindings          :',
      [(b['pgre_id'], b['vps_id']) for b in
       kw('pgre.sync.binding', 'search_read', [], {'domain': [['model', '=', 'res.company']],
                                                    'fields': ['pgre_id', 'vps_id'],
                                                    'order': 'pgre_id', 'limit': 0})])

print()
print('=== engine state (must be paused / dry-run) ===')
for k in ('pgre_sync.enabled', 'pgre_sync.dry_run'):
    print('  %-20s = %s' % (k, kw('ir.config_parameter', 'search_read', [],
                                 {'domain': [['key', '=', k]], 'fields': ['value'],
                                  'limit': 1})[0]['value']))
print('  crons paused            :',
      [(c['id'], c['active']) for c in
       kw('ir.cron', 'read', [[42, 67, 68]], {'fields': ['id', 'active']})])

print()
print('=== cursors ===')
for c in kw('pgre.sync.cursor', 'search_read', [], {'fields': ['model', 'last_write_date']}):
    print('  %-16s %s' % (c['model'], c['last_write_date']))