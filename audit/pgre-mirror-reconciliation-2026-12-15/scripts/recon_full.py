# Read-only full reconciliation PGRE (source of truth) vs pgre_clone.
# Run: docker exec -i pgre_clone_odoo odoo shell -d pgre_clone --no-http < recon_full.py
import csv, os, collections
OUT = '/var/lib/odoo/recon_%s' % os.environ.get('RUN', 'run')
os.makedirs(OUT, exist_ok=True)
remote = env['pgre.sync.runner'].search([], limit=1)._build_remote(); remote.authenticate()
LIVE = ('posted', 'in_process', 'paid')

def fetch(model, fields, domain=None):
    return {r['id']: r for r in remote.search_read(model, domain or [], fields, order='id', batch=1000,
                                                   context={'active_test': False})}

def m2o(v): return v[1] if v else ''

# ---- id maps pgre -> local (sync bindings + bulk-load xmlids) ----
def idmap(model, prefix):
    m = {}
    env.cr.execute("select name, res_id from ir_model_data where module='pgre_master' and model=%s", (model,))
    for name, rid in env.cr.fetchall():
        if name.startswith(prefix) and name[len(prefix):].isdigit():
            m[int(name[len(prefix):])] = rid
    env.cr.execute("select pgre_id, vps_id from pgre_sync_binding where model=%s and vps_id is not null and state<>'deleted_source'", (model,))
    for p, v in env.cr.fetchall():
        m[p] = v
    return m

pay_map, move_map, line_map = idmap('account.payment', 'payment_'), idmap('account.move', 'move_'), idmap('account.move.line', 'line_')

# ---- source ----
src_pay = fetch('account.payment', ['name', 'date', 'amount', 'state', 'partner_id', 'journal_id', 'move_id', 'payment_type', 'company_id', 'memo'])
src_move = fetch('account.move', ['name', 'date', 'state', 'move_type', 'amount_total', 'partner_id', 'journal_id', 'company_id', 'ref'])
print('source payments', len(src_pay), 'moves', len(src_move))

# payment moves map through their payment
for pid, r in src_pay.items():
    if pid in pay_map and r['move_id'] and r['move_id'][0] not in move_map:
        env.cr.execute('select move_id from account_payment where id=%s', (pay_map[pid],))
        row = env.cr.fetchone()
        if row and row[0]:
            move_map[r['move_id'][0]] = row[0]

# ---- local ----
env.cr.execute("""select p.id, m.name, p.date, p.amount, p.state, rp.name, j.name->>'en_US', p.move_id, m.state
  from account_payment p left join account_move m on m.id=p.move_id left join res_partner rp on rp.id=p.partner_id
  left join account_journal j on j.id=p.journal_id""")
loc_pay = {r[0]: r for r in env.cr.fetchall()}
env.cr.execute("""select m.id, m.name, m.date, m.amount_total, m.state, rp.name, j.name->>'en_US', m.move_type, m.origin_payment_id
  from account_move m left join res_partner rp on rp.id=m.partner_id left join account_journal j on j.id=m.journal_id""")
loc_move = {r[0]: r for r in env.cr.fetchall()}

def norm(s): return ' '.join((s or '').split()).lower()

def compare(kind, src, mp, loc, amount_key, loc_state_idx, writer):
    counts = collections.Counter()
    for sid, r in src.items():
        live = r['state'] in LIVE
        lid = mp.get(sid)
        l = loc.get(lid) if lid else None
        issues = []
        if not l:
            if live: issues.append('MISSING on mirror')
            else: counts['source not live, not mirrored (ok)'] += 1; continue
        else:
            llive = (l[loc_state_idx] in LIVE) or (kind == 'payment' and l[8] == 'posted')
            if live != llive: issues.append('STATE pgre=%s mirror=%s' % (r['state'], l[loc_state_idx]))
            if live and llive:
                if abs((r[amount_key] or 0) - float(l[3] or 0)) >= 0.01: issues.append('AMOUNT pgre=%s mirror=%s' % (r[amount_key], l[3]))
                if str(r['date']) != str(l[2]): issues.append('DATE pgre=%s mirror=%s' % (r['date'], l[2]))
                if norm(r['name']) != norm(l[1]): issues.append('NUMBER pgre=%s mirror=%s' % (r['name'], l[1]))
                if norm(m2o(r['partner_id'])) != norm(l[5]): issues.append('PARTNER pgre=%s mirror=%s' % (m2o(r['partner_id']), l[5]))
                if norm(m2o(r['journal_id'])) != norm(l[6]): issues.append('JOURNAL pgre=%s mirror=%s' % (m2o(r['journal_id']), l[6]))
        if not issues:
            counts['match'] += 1; continue
        for i in issues: counts[i.split(' ')[0]] += 1
        writer.writerow([kind, sid, r['name'], r['date'], m2o(r['company_id']), r.get('move_type', r.get('payment_type')),
                         m2o(r['partner_id']), m2o(r['journal_id']), r[amount_key], r['state'], lid or '', ' | '.join(issues)])
    # extra: live local records with no pgre link
    linked = set(mp.values())
    for lid, l in loc.items():
        if lid in linked: continue
        if kind == 'move' and l[8]: continue  # payment move: judged with its payment
        llive = l[loc_state_idx] in LIVE
        if llive:
            counts['EXTRA'] += 1
            writer.writerow([kind, '', l[1], l[2], '', l[7] if kind == 'move' else '', l[5], l[6], l[3], l[loc_state_idx], lid, 'EXTRA on mirror (no PGRE source)'])
    return counts

with open(OUT + '/records_diff.csv', 'w', newline='') as f:
    w = csv.writer(f)
    w.writerow(['kind', 'pgre_id', 'number', 'date', 'company', 'type', 'partner', 'journal', 'amount', 'pgre_state', 'mirror_id', 'issues'])
    cp = compare('payment', src_pay, pay_map, loc_pay, 'amount', 4, w)
    pay_move_ids = {r['move_id'][0] for r in src_pay.values() if r['move_id']}
    cm = compare('move', {k: v for k, v in src_move.items() if k not in pay_move_ids}, move_map, loc_move, 'amount_total', 4, w)
print('PAYMENTS', dict(cp)); print('MOVES', dict(cm))

# ---- allocations (partial reconciles), compared per (debit move, credit move) ----
src_part = list(remote.search_read('account.partial.reconcile', [], ['debit_move_id', 'credit_move_id', 'amount'], order='id', batch=2000))
line_ids = sorted({p['debit_move_id'][0] for p in src_part} | {p['credit_move_id'][0] for p in src_part})
line_move, line_acct = {}, {}
for i in range(0, len(line_ids), 1000):
    for r in remote.read('account.move.line', line_ids[i:i + 1000], ['move_id', 'account_id']):
        line_move[r['id']] = r['move_id'][0]; line_acct[r['id']] = m2o(r['account_id'])
S = collections.defaultdict(float); S_acct = {}
for p in src_part:
    k = (line_move[p['debit_move_id'][0]], line_move[p['credit_move_id'][0]])
    S[k] += p['amount']; S_acct[k] = line_acct[p['debit_move_id'][0]]
rev = {v: k for k, v in move_map.items()}
env.cr.execute("""select dl.move_id, cl.move_id, pr.amount, a.code_store::text, a.name->>'en_US' from account_partial_reconcile pr
  join account_move_line dl on dl.id=pr.debit_move_id join account_move_line cl on cl.id=pr.credit_move_id
  join account_account a on a.id=dl.account_id""")
L = collections.defaultdict(float); L_acct = {}; L_local = {}
for dm, cm_, amt, code, an in env.cr.fetchall():
    k = (rev.get(dm, 'L%s' % dm), rev.get(cm_, 'L%s' % cm_))
    L[k] += float(amt); L_acct[k] = an; L_local[k] = (dm, cm_)
srcname = lambda mid: src_move[mid]['name'] if mid in src_move else str(mid)
locname = lambda mid: loc_move[mid][1] if mid in loc_move else str(mid)
ca = collections.Counter()
with open(OUT + '/allocations_diff.csv', 'w', newline='') as f:
    w = csv.writer(f)
    w.writerow(['debit_doc', 'credit_doc', 'partner', 'account', 'pgre_amount', 'mirror_amount', 'issue'])
    for k in sorted(set(S) | set(L), key=str):
        a, b = S.get(k, 0.0), L.get(k, 0.0)
        if abs(a - b) < 0.01: ca['match'] += 1; continue
        if isinstance(k[0], str) or isinstance(k[1], str):
            dm, cm_ = L_local[k]; names = (locname(dm), locname(cm_)); part = loc_move.get(dm, [None] * 6)[5]
            issue = 'mirror-only allocation (a side has no PGRE source)'
        else:
            names = (srcname(k[0]), srcname(k[1])); part = m2o(src_move.get(k[0], {}).get('partner_id'))
            issue = 'MISSING on mirror' if b == 0 else ('EXTRA on mirror' if a == 0 else 'AMOUNT differs')
        ca[issue] += 1
        w.writerow([names[0], names[1], part, S_acct.get(k) or L_acct.get(k), round(a, 2), round(b, 2), issue])
print('ALLOCATIONS', dict(ca))
print('OUT', OUT)
env.cr.rollback()
