"""Read-only: every entry that is not reconciled between sgc_mt_parkgroup (Odoo) and PGRE, with a remark per item.

Reconciled = same company, date and lines (account name + amount), multiset as in recon_score.py. What is left is
paired where possible (sync binding, then same number, then same company/date/amount, then same company/amounts) and
each item gets a category, a plain remark and the action it needs.
usage: python unreconciled_list.py <dir> <out.xlsx>
  <dir> holds pgre_now3.pkl (pgre_export.py), odoo_now3.json (export.sql), meta3.txt, odoo_nonposted3.txt
"""
import json, pickle, re, sys
from datetime import date
from collections import Counter, defaultdict
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

D, OUT = sys.argv[1], sys.argv[2]
sys.path.insert(0, r'C:\Parkgroup Data\audit\pgre-funds-gsheet-2026-11-24\scripts')
from ro import call  # noqa: E402  read-only PGRE client

O2P = {1: 6, 58: 2, 64: 1, 65: 3, 66: 4, 67: 5, 68: 7}
P2O = {v: k for k, v in O2P.items()}
CN = {1: 'PHI', 2: 'PGI', 3: 'PRED', 4: 'PBR', 5: 'AIWA', 6: 'PRES', 7: 'PINV'}
LOCK = {1: '2025-05-31', 58: '2023-10-31', 64: '2025-01-31', 65: '2024-05-31', 66: '2023-10-31', 67: '2024-11-30',
        68: '2025-07-31'}  # Odoo company -> lock date in force 2 Dec 2026
ak = lambda n: re.sub(r'\s+', ' ', (n or '').strip().lower())
norm = lambda s: re.sub(r'\s*\[.*?\]\s*$', '', (s or '').strip())
fp = lambda ls: tuple(sorted((a, b) for a, b in ls if abs(b) >= 0.005))
fee = lambda t, r: t == 'out_invoice' and re.search('fee|dld|oqood|admin', r or '', re.I)


def onet(ls):
    """Owner rule 3 Dec: PRY admin fee = standard 5,250 less a discount line; PGRE books only the net fee."""
    ls = [(ak(a), round(b, 2)) for a, b in ls]
    d = sum(b for a, b in ls if a == 'admin fee discount')
    if not d:
        return ls
    ls = [x for x in ls if x[0] != 'admin fee discount']
    i = next(i for i, x in enumerate(ls) if x[0] == 'admin fee')
    ls[i] = ('admin fee', round(ls[i][1] + d, 2))
    return ls

P = pickle.load(open(D + '/pgre_now3.pkl', 'rb'))
O = {o['id']: o for o in json.load(open(D + '/odoo_now3.json', encoding='utf-8'))}
meta = {}
for r in open(D + '/meta3.txt', encoding='utf-8'):
    f = r.rstrip('\n').split('|')
    meta[int(f[0])] = dict(stmt=f[1] == 't', plan=f[2] == 't', partner=f[3], ref=f[4], user=f[5], jtype=f[6])
ostate = defaultdict(set)
for r in open(D + '/odoo_nonposted3.txt', encoding='utf-8'):
    c, n, s = r.rstrip('\n').split('|')
    ostate[(O2P.get(int(c)), norm(n))].add(s)

acc = {i: ak(a['name']) for i, a in P['acc'].items()}
pl = defaultdict(list)
for l in P['lines']:
    if l['account_id']:
        pl[l['move_id'][0]].append((acc[l['account_id'][0]], round(l['balance'], 2)))
pm = {m['id']: m for m in P['moves']}
pk = {i: (m['company_id'][0], m['date'], fp(pl[i])) for i, m in pm.items() if m['state'] == 'posted'}
ol = {i: fp(onet((x[0], x[1]) for x in (o['ls'] or []))) for i, o in O.items()}
ok = {i: (O2P[o['co']], o['date'], ol[i]) for i, o in O.items()}
both = Counter(pk.values()) & Counter(ok.values())


# identical entries (same key) are paired by number first, then by sync link, then in id order, so that when PGRE
# holds several identical entries the one reported missing is the one Odoo really lacks
pg_k, od_k = defaultdict(list), defaultdict(list)
for i, k in sorted(pk.items()):
    pg_k[k].append(i)
for i, k in sorted(ok.items()):
    od_k[k].append(i)
_p2m = {p['id']: p['move_id'][0] for p in P['pays'] if p.get('move_id')}
matched_by, lp, lo = {}, set(), []
for k in set(pg_k) | set(od_k):
    ps, os_ = list(pg_k.get(k, [])), list(od_k.get(k, []))
    for rule in ('number', 'binding', 'order'):
        for o in list(os_):
            if rule == 'number':
                c = [p for p in ps if norm(pm[p]['name']) == norm(O[o]['name'])]
            elif rule == 'binding':
                tg = {pid if kk == 'm' else _p2m.get(pid) for kk, pid, _ in (O[o]['b'] or [])}
                c = [p for p in ps if p in tg]
            else:
                c = ps[:1]
            if c:
                matched_by[c[0]] = O[o]['name']; ps.remove(c[0]); os_.remove(o)
    lp |= set(ps); lo += os_
lo.sort()
same_content = defaultdict(list)
for i, k in pk.items():
    same_content[(k[0], k[1], tuple(sorted(b for _, b in k[2])))].append(i)
print('PGRE posted', len(pk), 'unmatched', len(lp), '| Odoo posted', len(ok), 'unmatched', len(lo))
tot = lambda ls: round(sum(b for _, b in ls if b > 0), 2)
amts = lambda ls: tuple(sorted(b for _, b in ls))
pay2move = {p['id']: p['move_id'][0] for p in P['pays'] if p.get('move_id')}
pays = {p['id']: p for p in P['pays']}
byname, bydt, byam = defaultdict(list), defaultdict(list), defaultdict(list)
for i in sorted(lp):
    m = pm[i]; c = m['company_id'][0]
    byname[(c, norm(m['name']))].append(i)
    bydt[(c, m['date'], tot(pl[i]))].append(i)
    byam[(c, amts(fp(pl[i])))].append(i)
pstate_name, byname_all = defaultdict(set), defaultdict(list)
for m in P['moves']:
    pstate_name[(m['company_id'][0], norm(m['name']))].add(m['state'])
    if m['state'] == 'posted':
        byname_all[(m['company_id'][0], norm(m['name']))].append(m['id'])

# pair Odoo leftovers with PGRE leftovers
pair, used = {}, set()
for how in ('binding', 'number', 'date+amount', 'amounts'):
    for i in lo:
        if i in pair:
            continue
        o = O[i]; c = O2P[o['co']]
        if meta.get(i, {}).get('stmt'):  # bank-file lines never pair: their numbers collide with PGRE's
            continue
        if how == 'binding':
            cand = [pid if k == 'm' else pay2move.get(pid) for k, pid, _ in (o['b'] or [])]
        elif how == 'number':
            cand = byname.get((c, norm(o['name'])), [])
        elif how == 'date+amount':
            cand = bydt.get((c, o['date'], tot(ol[i])), [])
        else:  # same amounts, nearest date within 92 days (installment amounts repeat every month)
            dd = lambda p: abs((date.fromisoformat(pm[p]['date']) - date.fromisoformat(o['date'])).days)
            cand = sorted((p for p in byam.get((c, amts(ol[i])), []) if dd(p) <= 92), key=dd)
        cand = [p for p in cand if p in lp and p not in used]
        if cand:
            pair[i] = (cand[0], how); used.add(cand[0])

held_by = {**matched_by, **{p: O[i]['name'] + ' (differs, see IN BOTH sheet)' for i, (p, _) in pair.items()}}
fmt = lambda ls: '; '.join('%s %s' % (a, '{:,.2f}'.format(b)) for a, b in ls)


def diff(i, p):
    o, m = O[i], pm[p]
    a, b = Counter(ol[i]), Counter(fp(pl[p]))
    only_o, only_p = list((a - b).elements()), list((b - a).elements())
    parts, cat = [], []
    if norm(o['name']) != norm(m['name']):
        parts.append('number: Odoo %s, PGRE %s' % (norm(o['name']), m['name'])); cat.append('number')
    if o['date'] != m['date']:
        parts.append('date: Odoo %s, PGRE %s' % (o['date'], m['date'])); cat.append('date')
    if only_o or only_p:
        oa, pa = Counter(x[1] for x in only_o), Counter(x[1] for x in only_p)
        if oa == pa:  # same amounts, other account
            moves = []
            for amt in sorted(oa):
                x = sorted({n for n, v in only_o if v == amt}); y = sorted({n for n, v in only_p if v == amt})
                moves.append("%s on '%s' in Odoo, '%s' in PGRE" % ('{:,.2f}'.format(amt), '/'.join(x), '/'.join(y)))
            parts.append('account: ' + ' | '.join(moves)); cat.append('account')
        else:
            parts.append('lines: Odoo has [%s], PGRE has [%s]' % (fmt(only_o), fmt(only_p))); cat.append('amount')
    return cat, '; '.join(parts)


CAT_PAIR = {
    'account': ('Same entry, booked to a different account',
                'Repoint the Odoo line to the PGRE account (pair by name), then re-reconcile.'),
    'amount': ('Same entry, amounts or lines differ',
               'Finance to confirm which amount is right against the source document; correct Odoo if PGRE is right.'),
    'date': ('Same entry, date differs', 'Change the Odoo date to the PGRE date (check lock dates first).'),
    'number': ('Same entry, number differs only', 'No money effect; renumber only if Finance wants identical numbers.'),
}
rows = []
lockd = lambda co, d: d <= LOCK[co]
for i in lo:
    o = O[i]; c = O2P[o['co']]; mt = meta.get(i, {}); amt_o = tot(ol[i])
    base = dict(co=CN[c], oid=i, oname=norm(o['name']), odate=o['date'], oamt=amt_o, partner=mt.get('partner', ''),
                ref=mt.get('ref') or (o['ref'] or ''), olines=fmt(ol[i]), user=mt.get('user', ''), created=o['cd'])
    if i in pair:
        p, how = pair[i]; m = pm[p]; cats, txt = diff(i, p)
        main = next((k for k in ('amount', 'account', 'date', 'number') if k in cats), 'number')
        cat, act = CAT_PAIR[main]
        if lockd(o['co'], min(o['date'], m['date'])):
            act = 'In a locked period (Odoo lock %s): leave, or lift the lock with Finance to correct.' % LOCK[o['co']]
        rows.append(dict(base, side='Both (differ)', cat=cat, pid=p, pname=m['name'], pdate=m['date'], pamt=tot(fp(pl[p])),
                         plines=fmt(fp(pl[p])), remark='Paired by %s. Difference: %s.' % (how, txt), action=act))
        continue
    st = pstate_name.get((c, norm(o['name'])), set())
    tg = [pid if k == 'm' else pay2move.get(pid) for k, pid, _ in (o['b'] or [])]
    tg = [pm[x] for x in tg if x in pm]
    st |= {m['state'] for m in tg}
    bp = [pays[pid] for k, pid, _ in (o['b'] or []) if k == 'p' and pid in pays]  # PGRE payments (may have no entry)
    st |= {{'canceled': 'cancel'}.get(p['state'], p['state']) for p in bp if not p['move_id']}
    twin = [p for p in same_content.get((c, o['date'], tuple(sorted(b for _, b in ol[i]))), []) if p in held_by]
    twin += [m['id'] for m in tg if m['id'] in held_by and m['id'] not in twin]
    samenum = [p for p in byname_all.get((c, norm(o['name'])), []) if p in held_by]
    pg_names = ', '.join(sorted({m['name'] for m in tg} | {p['name'] or 'PGRE payment id %d' % p['id'] for p in bp} or {norm(o['name'])}))
    if mt.get('stmt'):
        cat = 'Bank statement line, not in PGRE as is'
        rem = ('Line imported from the bank statement file into Odoo (%s journal). PGRE has no entry with these lines; '
               'PGRE posts its own receipt/payment for this money.' % (o['j'] or ''))
        act = 'Kept (owner 2 Dec). Match it to the receipt/payment that mirrors PGRE in bank reconciliation.'
    elif mt.get('plan') or (o['type'] in ('out_invoice', 'out_refund') and not o['b']):
        cat = 'Odoo payment-plan invoice' if not fee(o['type'], base['ref'] + o['name']) else 'Odoo fee invoice'
        rem = 'Raised by Odoo from the contract payment plan. PGRE bills installments on its own (in advance) schedule.'
        act = 'Kept (owner rule 13 Nov, reconfirmed 2 Dec). Expected difference, no action.'
    elif 'cancel' in st and 'posted' not in st:
        cat = 'Cancelled in PGRE, kept in Odoo'
        rem = 'PGRE cancelled the record this was copied from (%s).' % pg_names + (' Same company, date and amounts as PGRE %s, which is matched to Odoo %s.'
                                                 % (pm[twin[0]]['name'], held_by[twin[0]]) if twin else '')
        act = 'Owner rule 2 Dec: delete in Odoo.'
    elif 'draft' in st and 'posted' not in st:
        cat = 'Draft in PGRE, posted in Odoo'
        rem = 'PGRE holds %s as a draft (not posted).' % pg_names
        act = 'Set the Odoo entry to draft like PGRE (as done for AIWA PCSH2/2026/00002), or wait for PGRE to post it.'
    elif twin:
        p = pm[twin[0]]
        cat = 'Likely duplicate in Odoo'
        rem = ('PGRE %s (same company, date and amounts: %s, %s) is already held by Odoo %s; this looks like a second copy.'
               % (p['name'], p['date'], '{:,.2f}'.format(tot(fp(pl[p['id']]))), held_by[p['id']]))
        act = ('Delete this Odoo entry (keep the matched one), after checking what it is reconciled with.'
               if p['id'] in matched_by else 'Odoo holds this PGRE entry twice. Keep the copy whose accounts equal PGRE '
               '(check the bank line), delete the other.')
    elif lockd(o['co'], o['date']):
        cat = 'Not in PGRE, locked period'
        rem = 'No PGRE entry by number, link or content, but dated inside the Odoo lock (%s), so it was not deleted.' % LOCK[o['co']]
        act = 'Finance to decide: lift the lock and delete, or leave.'
    elif tg:
        cat = 'Linked to a PGRE entry with other content'
        rem = 'The sync links it to PGRE %s, whose lines differ: PGRE has [%s].' % (
            tg[0]['name'], fmt(fp(pl[tg[0]['id']])))
        act = 'Finance to confirm against the receipt/voucher; correct Odoo to PGRE if PGRE is right.'
    elif bp and bp[0]['state'] == 'draft':
        cat = 'Draft in PGRE, posted in Odoo'
        rem = 'PGRE holds payment %s as a draft with no journal entry.' % (bp[0]['name'] or bp[0]['id'])
        act = 'Set the Odoo entry to draft like PGRE (as done for AIWA PCSH2/2026/00002), or wait for PGRE to post it.'
    elif bp:
        p = bp[0]
        cat = 'PGRE payment without a journal entry'
        rem = ("PGRE holds the payment %s (state '%s') with no journal entry, so PGRE's books do not carry this money; "
               "Odoo posted it." % (p['name'] or p['id'], p['state']))
        act = 'Finance to confirm in PGRE whether the payment is real; if not, delete in Odoo.'
    elif samenum:
        p = pm[samenum[0]]
        cat = 'Same number as a PGRE entry Odoo already holds'
        rem = ('PGRE %s is already held exactly by Odoo %s; this Odoo entry carries the same number with other lines '
               '(PGRE has [%s]).' % (p['name'], held_by[p['id']], fmt(fp(pl[p['id']]))))
        act = 'Extra entry in Odoo: Finance to confirm, then delete (owner rule 2 Dec).'
    elif o['b']:
        cat = 'Not in PGRE (sync link points at a deleted PGRE record)'
        rem = 'The PGRE record it was copied from no longer exists in PGRE.'
        act = 'Owner rule 2 Dec: delete, unless Finance shows PGRE has it.'
    else:
        cat = 'Not in PGRE'
        rem = 'No PGRE entry by number, link or content. Created in Odoo on %s by %s.' % (o['cd'], base['user'] or '?')
        act = 'Owner rule 2 Dec: delete, unless Finance shows PGRE has it.'
    rows.append(dict(base, side='Odoo only', cat=cat, remark=rem, action=act))

# PGRE-only rest: fetch partner/ref/create date read-only
rest = sorted(lp - used)
ext = {}
for k in range(0, len(rest), 500):
    for r in call('account.move', 'read', rest[k:k + 500], ['partner_id', 'ref', 'create_date', 'create_uid'],
                  context={'allowed_company_ids': [1, 2, 3, 4, 5, 6, 7]}):
        ext[r['id']] = r
for p in rest:
    m = pm[p]; c = m['company_id'][0]; co = P2O[c]; e = ext.get(p, {}); ls = fp(pl[p])
    base = dict(co=CN[c], side='PGRE only', pid=p, pname=m['name'], pdate=m['date'], pamt=tot(ls), plines=fmt(ls),
                partner=(e.get('partner_id') or [0, ''])[1], ref=e.get('ref') or '', created=(e.get('create_date') or '')[:10],
                user=(e.get('create_uid') or [0, ''])[1])
    ost = ostate.get((c, norm(m['name'])), set())
    if m['move_type'] in ('out_invoice', 'out_refund') and not fee(m['move_type'], (m['ref'] or '') + m['name']):
        cat = 'PGRE installment invoice'
        rem = 'PGRE bills installments in advance; Odoo raises its own from the payment plan, so it is not copied.'
        act = 'Expected difference (owner rule 13 Nov). No action.'
    elif lockd(co, m['date']):
        cat = 'Missing in Odoo, locked period'
        rem = 'Posted in PGRE on %s, dated inside the Odoo lock (%s).' % (base['created'], LOCK[co])
        act = 'Lift the lock with Finance and copy it, or accept as an opening difference.'
    elif ost:
        cat = 'In Odoo but not posted'
        rem = 'Odoo holds %s as %s.' % (m['name'], '/'.join(sorted(ost)))
        act = 'Reset it to draft and post it in Odoo, if its lines equal PGRE.'
    elif base['created'] >= '2026-11-13':
        cat = 'Missing in Odoo, posted in PGRE after the sync stopped'
        rem = 'Created in PGRE on %s by %s; the PGRE sync has been paused since 13 Nov.' % (base['created'], base['user'])
        act = 'Copy when the sync resumes (or copy now).'
    else:
        cat = 'Missing in Odoo'
        rem = 'Posted in PGRE (created %s by %s); Odoo has no entry by number, link or content.' % (base['created'], base['user'])
        act = 'Copy it into Odoo, unless it is one of the entries Finance flagged as doubtful.'
    rows.append(dict(base, cat=cat, remark=rem, action=act))

# workbook
order = {'Both (differ)': 0, 'PGRE only': 1, 'Odoo only': 2}
rows.sort(key=lambda r: (order[r['side']], r['cat'], r['co'], r.get('odate') or r.get('pdate')))
COLS = [('No', 6), ('Company', 8), ('Side', 13), ('Category', 34), ('Odoo entry', 22), ('Odoo date', 11),
        ('Odoo amount', 14), ('PGRE entry', 22), ('PGRE date', 11), ('PGRE amount', 14), ('Difference', 13),
        ('Partner', 26), ('Reference', 26), ('Remark', 70), ('Action', 50), ('Odoo lines', 60), ('PGRE lines', 60),
        ('Created on', 11), ('Created by', 16), ('Odoo id', 9), ('PGRE id', 9)]
wb = openpyxl.Workbook()
hdr_fill, bold = PatternFill('solid', fgColor='203068'), Font(bold=True, color='FFFFFF')


def sheet(ws, data):
    ws.append([c for c, _ in COLS])
    for j, (_, w) in enumerate(COLS, 1):
        ws.cell(1, j).fill, ws.cell(1, j).font = hdr_fill, bold
        ws.column_dimensions[openpyxl.utils.get_column_letter(j)].width = w
    for n, r in enumerate(data, 1):
        d = round((r.get('oamt') or 0) - (r.get('pamt') or 0), 2) if r['side'] == 'Both (differ)' else None
        ws.append([n, r['co'], r['side'], r['cat'], r.get('oname'), r.get('odate'), r.get('oamt'), r.get('pname'),
                   r.get('pdate'), r.get('pamt'), d, r.get('partner'), r.get('ref'), r['remark'], r['action'],
                   r.get('olines'), r.get('plines'), r.get('created'), r.get('user'), r.get('oid'), r.get('pid')])
    for row in ws.iter_rows(min_row=2):
        for j in (7, 10, 11):
            row[j - 1].number_format = '#,##0.00'
        for j in (14, 15):
            row[j - 1].alignment = Alignment(wrap_text=True, vertical='top')
    ws.freeze_panes = 'E2'
    ws.auto_filter.ref = ws.dimensions


s = wb.active; s.title = 'SUMMARY'
s.append(['Odoo (sgc_mt_parkgroup) vs PGRE: unreconciled items, read ' + date.today().strftime('%d %b %Y').lstrip('0')]); s['A1'].font = Font(bold=True, size=13)
s.append(['PGRE posted %d, Odoo posted %d, reconciled %d (%.1f%% of PGRE, %.1f%% of Odoo).'
          % (len(pk), len(ok), sum(both.values()), 100 * sum(both.values()) / len(pk), 100 * sum(both.values()) / len(ok))])
s.append(['Reconciled = same company, date, accounts and amounts. Amounts are the sum of debits per entry.'])
s.append([])
s.append(['Side', 'Category', 'Items', 'Odoo amount', 'PGRE amount', 'Action'])
for c in s[5]:
    c.fill, c.font = hdr_fill, bold
agg = defaultdict(lambda: [0, 0.0, 0.0, ''])
for r in rows:
    a = agg[(r['side'], r['cat'])]; a[0] += 1; a[1] += r.get('oamt') or 0; a[2] += r.get('pamt') or 0; a[3] = r['action']
for (sd, cat), (n, x, y, act) in sorted(agg.items(), key=lambda kv: (order[kv[0][0]], -kv[1][0])):
    s.append([sd, cat, n, round(x, 2), round(y, 2), act if 'locked' not in act else 'See rows'])
s.append(['Total', '', len(rows)])
s.append([])
s.append(['By company', 'Both (differ)', 'PGRE only', 'Odoo only'])
for c in s[s.max_row]:
    c.fill, c.font = hdr_fill, bold
for co in CN.values():
    s.append([co] + [sum(1 for r in rows if r['co'] == co and r['side'] == sd) for sd in order])
for row in s.iter_rows(min_row=6):
    for j in (4, 5):
        row[j - 1].number_format = '#,##0.00'
for j, w in enumerate((16, 50, 8, 16, 16, 80), 1):
    s.column_dimensions[openpyxl.utils.get_column_letter(j)].width = w
sheet(wb.create_sheet('ALL ITEMS'), rows)
for sd, title in (('Both (differ)', 'IN BOTH - DIFFER'), ('PGRE only', 'PGRE ONLY'), ('Odoo only', 'ODOO ONLY')):
    sheet(wb.create_sheet(title), [r for r in rows if r['side'] == sd])
n_both = sum(r['side'] == 'Both (differ)' for r in rows)
assert n_both + sum(r['side'] == 'PGRE only' for r in rows) == len(lp), 'PGRE side does not tie'
assert n_both + sum(r['side'] == 'Odoo only' for r in rows) == len(lo), 'Odoo side does not tie'
wb.save(OUT)
for (sd, cat), (n, x, y, _) in sorted(agg.items(), key=lambda kv: (order[kv[0][0]], -kv[1][0])):
    print('%-14s %-55s %5d  odoo %15s  pgre %15s' % (sd, cat, n, '{:,.2f}'.format(x), '{:,.2f}'.format(y)))
print('rows', len(rows), '->', OUT)
