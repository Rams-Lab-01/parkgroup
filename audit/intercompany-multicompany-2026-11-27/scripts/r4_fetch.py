"""Fetch every posted journal line from PGRE (read-only XML-RPC) and from the R1 clone (psql), cache as JSON.
Usage: python r4_fetch.py <workdir>"""
import json, os, subprocess, sys
sys.path.insert(0, r'C:\Parkgroup Data\audit\pgre-funds-gsheet-2026-11-24\scripts')
import ro

W = sys.argv[1]
os.makedirs(W, exist_ok=True)
ctx = {'allowed_company_ids': [1, 2, 3, 4, 5, 6, 7]}

if not os.path.exists(f'{W}/pgre_lines.json'):
    acc = {}
    for pc in range(1, 8):
        for a in ro.call('account.account', 'search_read', [('company_ids', 'in', [pc])], fields=['name', 'code', 'account_type'],
                         context={'allowed_company_ids': [pc]}):
            acc[f'{pc}:{a["id"]}'] = [a['name'], a['code'], a['account_type']]
    lines, last = [], 0
    F = ['date', 'balance', 'account_id', 'company_id', 'move_id', 'partner_id', 'name', 'journal_id']
    while True:
        b = ro.call('account.move.line', 'search_read', [('parent_state', '=', 'posted'), ('id', '>', last)], fields=F,
                    order='id', limit=5000, context=ctx)
        if not b:
            break
        last = b[-1]['id']
        lines += [[l['id'], l['company_id'][0], l['account_id'] and l['account_id'][0], l['date'], round(l['balance'], 2),
                   l['move_id'][0], l['move_id'][1], l['partner_id'] and l['partner_id'][1], l['name'],
                   l['journal_id'] and l['journal_id'][1]] for l in b]
        print('pgre', len(lines), flush=True)
    json.dump({'acc': acc, 'lines': lines}, open(f'{W}/pgre_lines.json', 'w'))

bound = subprocess.run(['ssh', 'vps-root', 'cd /root/remirror_r1 && sh r1_clone.sh psql'], capture_output=True, text=True,
    input="copy (select distinct pgre_id from pgre_sync_binding where model='account.move') to stdout", check=True).stdout.split()
st = {}
ids = [int(x) for x in bound]
for i in range(0, len(ids), 2000):
    for m in ro.call('account.move', 'search_read', [('id', 'in', ids[i:i + 2000])], fields=['state'], context=ctx):
        st[m['id']] = m['state']
pb = subprocess.run(['ssh', 'vps-root', 'cd /root/remirror_r1 && sh r1_clone.sh psql'], capture_output=True, text=True,
    input="copy (select distinct pgre_id from pgre_sync_binding where model='account.payment') to stdout", check=True).stdout.split()
pids = [int(x) for x in pb]
paymove = {}
for i in range(0, len(pids), 2000):
    for r in ro.call('account.payment', 'search_read', [('id', 'in', pids[i:i + 2000])], fields=['move_id', 'state'], context=ctx):
        paymove[r['id']] = [r['move_id'] and r['move_id'][0], r['state']]
print('pgre bound payments', len(pids), 'found', len(paymove))
json.dump({'state': st, 'bound': len(ids), 'paymove': paymove}, open(f'{W}/pgre_bound_state.json', 'w'))
print('pgre bound moves', len(ids), 'found', len(st))
sql = r"""copy (select l.id, l.company_id, l.account_id, a.name->>'en_US', a.code_store->>(l.company_id::text), a.account_type,
  l.date, round(l.balance,2), m.id, m.name, coalesce(p.name,''), coalesce(b.pgre_id,0), m.move_type, coalesce(m.sgc_sale_contract_id,0),
  m.create_date::date, coalesce(j.name->>'en_US',''), coalesce(m.ref,''), coalesce(l.name,''), (pay.id is not null),
  coalesce(m.reversed_entry_id,0), coalesce(m.sold_id,0), coalesce(m.invoice_origin,''), coalesce(pay.id,0), coalesce(pb.pgre_id,0), coalesce(pr.name,'')
 from account_move_line l join account_move m on m.id=l.move_id join account_account a on a.id=l.account_id
 left join res_partner p on p.id=l.partner_id left join account_journal j on j.id=m.journal_id
 left join pgre_sync_binding b on b.model='account.move' and b.vps_id=m.id
 left join account_payment pay on pay.move_id=m.id
 left join pgre_sync_binding pb on pb.model='account.payment' and pb.vps_id=pay.id
 left join property_project pr on pr.id=m.project_id
 where m.state='posted') to stdout with csv"""
out = subprocess.run(['ssh', 'vps-root', 'cd /root/remirror_r1 && sh r1_clone.sh psql'], input=sql, capture_output=True,
                     text=True, encoding='utf-8', check=True).stdout
open(f'{W}/sgc_lines.csv', 'w', encoding='utf-8').write(out)
print('sgc', out.count('\n'))
