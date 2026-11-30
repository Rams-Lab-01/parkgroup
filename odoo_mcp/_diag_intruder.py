import sys
sys.path.insert(0, r'C:\Parkgroup Data\odoo_mcp')
from sgc_target_read import connect, rpc

creds, uid, rid = connect()
db = creds['ODOO_DB']


def kw(model, method, args, kwargs=None):
    return rpc(creds['ODOO_URL'], 'object', 'execute_kw',
               [db, uid, creds['ODOO_API_KEY'], model, method, args, kwargs or {}], rid)


FIELDS = ['id', 'name', 'ref', 'narration', 'move_type', 'state',
          'company_id', 'journal_id', 'create_uid', 'create_date', 'line_ids']
DOMAIN = [['id', 'in', [39936, 39952, 40234, 40175]]]
rows = kw('account.move', 'search_read', [], {'domain': DOMAIN, 'fields': FIELDS, 'limit': 0})

for r in rows:
    print('=== move id=%s name=%s ref=%s' % (r['id'], r['name'], r['ref']))
    print('    type=%s state=%s' % (r['move_type'], r['state']))
    print('    company=%s journal=%s' % ((r['company_id'] or [0])[1], (r['journal_id'] or [0])[1]))
    print('    narration=%r' % ((r.get('narration') or '')[:160]))
    if r['line_ids']:
        lines = kw('account.move.line', 'read', [r['line_ids']],
                   {'fields': ['name', 'account_id', 'debit', 'credit', 'partner_id']})
        for l in lines:
            print('      line %-42s acct=%-30s D=%s C=%s' % (
                (l['name'] or '')[:42], (l['account_id'] or [0])[1][:30],
                l['debit'], l['credit']))
    print()

print('=== crons that ran since 06:40 ===')
CDOM = [['lastcall', '>=', '2026-10-08 06:40:00']]
CFIELDS = ['id', 'name', 'lastcall', 'nextcall', 'interval_number', 'interval_type', 'active']
for c in kw('ir.cron', 'search_read', [],
            {'domain': CDOM, 'fields': CFIELDS, 'order': 'lastcall desc'}):
    print('  id=%-4s %-46s every %s %-9s active=%s' % (
        c['id'], c['name'][:46], c['interval_number'], c['interval_type'], c['active']))

print()
print('mail.mail total :', kw('mail.mail', 'search_count', [[]]))
print('now-ish moves created in last 10 min:',
      kw('account.move', 'search_count', [[['create_date', '>=', '2026-10-08 06:55:00']]]))