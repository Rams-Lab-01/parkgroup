# Read-only: every posted PGRE entry vs its mirror copy, line by line (account, debit, credit).
import collections, csv
G = env['pgre.mirror.guard']
remote = env['pgre.sync.runner'].search([], limit=1)._build_remote(); remote.authenticate()
_, _, _, _, move_map, _, _ = G._snapshot(remote)
acct = G._idmap('account.account', 'account_')
src = collections.defaultdict(collections.Counter)
for r in remote.search_read('account.move.line', [('parent_state', '=', 'posted')], ['move_id', 'account_id', 'debit', 'credit'], order='id', batch=2000):
    if not r['account_id']: continue
    src[r['move_id'][0]][(acct.get(r['account_id'][0], 'pgre%s' % r['account_id'][0]), round(r['debit'], 2), round(r['credit'], 2))] += 1
loc = collections.defaultdict(collections.Counter)
env.cr.execute("select l.move_id, l.account_id, round(l.debit,2), round(l.credit,2) from account_move_line l join account_move m on m.id=l.move_id where m.state='posted' and l.account_id is not null")
for mid, a, d, c in env.cr.fetchall(): loc[mid][(a, float(d), float(c))] += 1
bad = []
for pid, lines in src.items():
    lid = move_map.get(pid)
    if lid and loc.get(lid) != lines: bad.append((pid, lid))
print('posted PGRE entries', len(src), '| line-identical on mirror', len(src) - len(bad), '| different', len(bad))
env.cr.execute("select a.id, a.code_store::text from account_account a"); codes = dict(env.cr.fetchall())
with open('/var/lib/odoo/recon_20261215b/lines_diff.csv', 'w', newline='') as f:
    w = csv.writer(f); w.writerow(['pgre_move', 'mirror_move', 'mirror_name', 'only_on_pgre', 'only_on_mirror'])
    for pid, lid in bad:
        env.cr.execute('select name from account_move where id=%s', (lid,)); name = env.cr.fetchone()[0]
        s, l = src[pid], loc.get(lid, collections.Counter())
        w.writerow([pid, lid, name, [(codes.get(k[0], k[0]), k[1], k[2]) for k in (s - l)], [(codes.get(k[0], k[0]), k[1], k[2]) for k in (l - s)]])
env.cr.rollback()
