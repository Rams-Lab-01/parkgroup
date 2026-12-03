"""Read-only: entry-by-entry verdict on the open items of unreconciled_list.py, against every reference we hold.

Evidence per item:
  bank     a bank/cash row with the same account, signed amount and date (+-10 days): PG Funds rows in the validated
           31-Oct proof (BANK SOURCE, to 31 Oct) and, for November, the bank statement lines imported into Odoo
  matchlog PGRE entries the 19-Nov bank reconciliation matched to bank rows (MATCH LOG)
  refs     correction register v3, cancel recheck, JV-still-in-voucher list, 31-Oct bank rec ITEMS, Nov reconciling items
  odoo     what the Odoo entry is reconciled with
  effect   company/month/account cells: does the fix move Odoo towards PGRE (bank accounts named)
Decided groups (statement lines, Odoo plan/fee invoices, PGRE installment invoices) are carried over unchanged.
usage: python unreconciled_verdict.py <dir> <items.xlsx> <proof.xlsx> <reports dir> <out.xlsx>
"""
import csv, json, pickle, re, sys
from collections import Counter, defaultdict
from datetime import date, datetime
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

D, ITEMS, PROOF, R, OUT = sys.argv[1:6]
O2P = {1: 6, 58: 2, 64: 1, 65: 3, 66: 4, 67: 5, 68: 7}
ak = lambda n: re.sub(r'\s+', ' ', (n or '').strip().lower())
norm = lambda s: re.sub(r'\s*\[.*?\]\s*$', '', (s or '').strip())
REF = re.compile(r'[A-Z0-9()]+/\d{4}/(?:\d{2}/)?\d+')
d10 = lambda a, b: abs((date.fromisoformat(a[:10]) - date.fromisoformat(b[:10])).days)
money = lambda x: '{:,.2f}'.format(x)

P = pickle.load(open(D + '/pgre_now3.pkl', 'rb'))
O = {o['id']: o for o in json.load(open(D + '/odoo_now3.json', encoding='utf-8'))}
meta_stmt = {int(r.split('|')[0]) for r in open(D + '/meta3.txt', encoding='utf-8') if r.split('|')[1] == 't'}
recw = {int(r.split('|')[0]): r.rstrip('\n').split('|', 1)[1] for r in open(D + '/recon3.txt', encoding='utf-8')}
acc = {i: ak(a['name']) for i, a in P['acc'].items()}
pm = {m['id']: m for m in P['moves']}
pl = defaultdict(list)
for l in P['lines']:
    if l['account_id']:
        pl[l['move_id'][0]].append((acc[l['account_id'][0]], round(l['balance'], 2)))
pid_by_name = defaultdict(list)
for m in P['moves']:
    pid_by_name[norm(m['name'])].append(m['id'])

# --- bank scopes: PGRE account -> scope (validated proof LIVE OCT GL), bank rows per scope
wb = openpyxl.load_workbook(PROOF, read_only=True)
scope = {}
for r in wb['LIVE OCT GL'].iter_rows(min_row=2, values_only=True):
    if r[4]:
        scope[acc[int(r[4])]] = r[0]
bank = defaultdict(list)  # scope -> [(date, amount, label)]
for r in wb['BANK SOURCE'].iter_rows(min_row=2, values_only=True):
    if r[0] and r[2] is not None:
        bank[r[0]].append((str(r[1])[:10], round(float(r[2]), 2), 'PG Funds %s row %s %s: %s' % (
            r[5], r[6], str(r[1])[:10], ' '.join(str(x) for x in (r[8], r[11]) if x)[:60])))
for i in meta_stmt:  # November statement lines imported into Odoo are bank-file rows
    o = O.get(i)
    for a, b, t in (o or {}).get('ls') or []:
        if ak(a) in scope and o['date'] > '2026-10-31':
            bank[scope[ak(a)]].append((o['date'], round(b, 2), 'bank statement %s %s' % (o['date'], norm(o['name']))))


def bank_hits(lines, dt):
    out = []
    for a, b in lines:
        sc = scope.get(ak(a))
        if not sc:
            continue
        h = [x for x in bank[sc] if abs(x[1] - b) < 0.005 and d10(x[0], dt) <= 10]
        if not h:  # one entry paid as several bank rows on the same day (+-1): subset sum
            day = [x for x in bank[sc] if d10(x[0], dt) <= 1 and x[1] * b > 0][:14]
            for k in range(1, 1 << len(day)):
                pick = [day[j] for j in range(len(day)) if k >> j & 1]
                if len(pick) > 1 and abs(sum(p[1] for p in pick) - b) < 0.005:
                    h = [(pick[0][0], b, '%d bank rows together: ' % len(pick) + '; '.join(p[2] for p in pick))]
                    break
        out.append((sc, b, h))
    return out


# --- MATCH LOG: PGRE entry -> bank rows
mlog = defaultdict(list)
w2 = openpyxl.load_workbook(R + '/PGD-Bank-Reconciliation-Statements-19Nov2026.xlsx', read_only=True)
for r in w2['MATCH LOG'].iter_rows(min_row=2, values_only=True):
    for ref in REF.findall(str(r[5] or '')):
        mlog[ref].append('%s (%s; bank %s %s)' % (r[1], r[0][:20] if r[0] else '', r[3] or '', r[4] or ''))

# --- references
refs = defaultdict(list)
w3 = openpyxl.load_workbook(R + '/PGD-Reconciliation-Correction-Register-LIVE-19Nov2026-TEAM-v3.xlsx', read_only=True, data_only=True)
rows = w3['REGISTER'].iter_rows(values_only=True)
for _ in range(3):
    next(rows)
hdr = [str(h) for h in next(rows)]
ix = {h: k for k, h in enumerate(hdr)}
for r in rows:
    for ref in REF.findall(str(r[ix['Posted entry ref(s) in PGRE']] or '')):
        refs[ref].append('Register %s: %s (%s)' % (r[ix['ID']], r[ix['Action']], r[ix['Confidence']]))
wc = openpyxl.load_workbook(R + '/PGD-Reconciliation-Cancel-Recheck-19Nov2026.xlsx', read_only=True, data_only=True)['ALL CANCEL ROWS']
it = wc.iter_rows(values_only=True); next(it)
for r in it:
    if r[4]:
        refs[str(r[4])].append('Cancel recheck %s: %s' % (r[0], r[10]))
wj = openpyxl.load_workbook(R + '/JV-Still-In-Journal-Voucher-31Oct-Recon-19Nov2026.xlsx', read_only=True, data_only=True)['Entries']
sec = ''
for r in wj.iter_rows(values_only=True):
    if r[0] and not r[1]:
        sec = str(r[0])
    elif r[1] and re.match(r'[A-Z]', str(r[1])) and r[0] != 'No.':
        refs[str(r[1])].append('JV list: ' + sec[:50])
wi = openpyxl.load_workbook(R + '/PGD-Bank-Reconciliation-31Oct2026.xlsx', read_only=True, data_only=True)['ITEMS']
it = wi.iter_rows(values_only=True); next(it)
for r in it:
    for ref in REF.findall(' '.join(str(c) for c in r if c)):
        refs[ref].append('31-Oct bank rec item %s: %s' % (r[1], r[9]))
for r in csv.DictReader(open(R + '/PGD-Nov-Reconciling-Items-24Nov2026.csv', encoding='utf-8')):
    for ref in REF.findall(r['reference'] + ' ' + r['detail']):
        refs[ref].append('Nov reconciling item: %s %s' % (r['side'], r['account']))

# --- month cells. Fixes interact (a bill and its refund, two copies of one payment), so each item is judged against
# a baseline where the other groups are already fixed: Odoo-only removals against Odoo with every pair corrected and
# every PGRE-only entry copied; pair fixes against Odoo with the rejected Odoo-only entries removed.
cell_p = defaultdict(float)
for i, m in pm.items():
    if m['state'] == 'posted':
        for a, b in pl[i]:
            cell_p[(m['company_id'][0], m['date'][:7], a)] += b
lo_ = lambda i: [(O[i]['date'], ak(a), round(b, 2)) for a, b, t in O[i]['ls'] or []]
lp_ = lambda p: [(pm[p]['date'], a, b) for a, b in pl[p]]


def apply(cells, c, minus, plus):
    for dt, a, b in minus:
        cells[(c, dt[:7], a)] -= b
    for dt, a, b in plus:
        cells[(c, dt[:7], a)] += b


def effect(cells, c, minus, plus):
    dl = defaultdict(float)
    apply(dl, c, minus, plus)
    better, worse, txt = 0, 0, []
    for k, v in dl.items():
        if abs(v) < 0.005:
            continue
        g0 = abs(cells[k] - cell_p[k]); g1 = abs(cells[k] + v - cell_p[k])
        if g1 < g0 - 0.005:
            better += 1
        elif g1 > g0 + 0.005:
            worse += 1
            txt.append('%s %s gap %s -> %s' % (scope.get(k[2], k[2]), k[1], money(g0), money(g1)))
    return better, worse, txt


cell_o = defaultdict(float)
for i, o in O.items():
    apply(cell_o, O2P[o['co']], [], lo_(i))
obank = defaultdict(list)  # (scope, amount) -> [(date, odoo id)]
for i, o in O.items():
    for a, b, t in o['ls'] or []:
        if ak(a) in scope:
            obank[(scope[ak(a)], round(b, 2))].append((o['date'], i))

# --- items
wbi = openpyxl.load_workbook(ITEMS, read_only=True)
H = None; items = []
for r in wbi['ALL ITEMS'].iter_rows(values_only=True):
    if H is None:
        H = {h: k for k, h in enumerate(r)}; continue
    items.append({h: r[k] for h, k in H.items()})
DECIDED = {'Bank statement line, not in PGRE as is', 'Odoo payment-plan invoice', 'Odoo fee invoice', 'PGRE installment invoice'}
work = [x for x in items if x['Category'] not in DECIDED]
co_of = lambda x: O2P[O[x['Odoo id']]['co']] if x['Odoo id'] else pm[x['PGRE id']]['company_id'][0]
B1 = defaultdict(float, cell_o)
for x in work:
    if x['Side'] == 'Both (differ)':
        apply(B1, co_of(x), lo_(x['Odoo id']), lp_(x['PGRE id']))
    elif x['Side'] == 'PGRE only':
        apply(B1, co_of(x), [], lp_(x['PGRE id']))
pays_ = {p['id']: p for p in P['pays']}
pg_amts = defaultdict(set)
for i_, m_ in pm.items():
    if m_['state'] == 'posted':
        pg_amts[m_['company_id'][0]] |= {abs(b) for _, b in pl[i_]}
pg_posted_name = defaultdict(set)
for m in P['moves']:
    if m['state'] == 'posted':
        pg_posted_name[m['company_id'][0]].add(norm(m['name']))


cref = lambda r: re.sub(r'\s+', ' ', re.sub(r'^(\s*\[[^\]]*\])+', '', r or '')).strip().lower()
od_ref, od_draft = defaultdict(list), defaultdict(list)
for i_, o_ in O.items():
    if o_['type'] != 'entry' and o_['ref']:
        od_ref[(O2P[o_['co']], cref(o_['ref']))].append((o_['name'], o_['amt']))
for r_ in open(D + '/odoo_np_ref3.txt', encoding='utf-8'):
    f_ = r_.rstrip('\n').split('|')
    if f_[2] == 'draft' and f_[3]:
        od_draft[(O2P.get(int(f_[1])), cref(f_[3]))].append((int(f_[0]), float(f_[4])))


pg_same = defaultdict(list)
for i_, m_ in pm.items():
    if m_['state'] == 'posted':
        pg_same[(m_['company_id'][0], m_['date'], tuple(sorted(pl[i_])))].append(i_)


def evidence(x):
    o = O.get(x['Odoo id']); m = pm.get(x['PGRE id'])
    names = {norm(n) for n in (x['Odoo entry'], x['PGRE entry']) if n}
    rf = sorted({h for n in names for h in refs.get(n, [])})
    ml = sorted(set(mlog.get(x['PGRE entry'], []))) if m else []
    bo = bank_hits([(a, b) for _, a, b in lo_(o['id'])], o['date']) if o else []
    bp = bank_hits(pl[m['id']], m['date']) if m else []
    bt = ['%s %s %s: %s' % (lab, sc, money(b), h[0][2] if h else 'NO bank row within 10 days')
          for lab, hh in (('Odoo', bo), ('PGRE', bp)) for sc, b, h in hh]
    return dict(rf=rf, ml=ml, bo=bo, bp=bp, Bank=' | '.join(bt)[:500], Refs=' | '.join(rf + ml)[:500],
                Recon=recw.get(o['id'], '')[:300] if o else '')


def carriers(oid, dt, sc, b, skip=()):
    return [j for d, j in obank[(sc, b)] if j != oid and j not in skip and d10(d, dt) <= 10]


out, removed, keep_twin = {}, set(), {}
# pass 1: Odoo only
for x in work:
    if x['Side'] != 'Odoo only':
        continue
    oid = x['Odoo id']; o = O[oid]; c = co_of(x); cat = x['Category']; e = evidence(x)
    bt, wr, tx = effect(B1, c, lo_(oid), [])
    bank_lines = e['bo']
    other = sorted({O[j]['name'] for sc, b, h in bank_lines for j in carriers(oid, o['date'], sc, b)})
    real_bank = any(h for _, _, h in bank_lines)
    twin_of = re.search(r'held by Odoo (\S+)', x['Remark'] or '')
    rec = e['Recon']
    rec_bills = [n for n in re.split(r',\s*', rec) if n.startswith('BILL/')]
    ref_txt = (o['ref'] or '') + ' ' + (x['Reference'] or '')
    pay_state = {pays_[pid_]['state'] for k, pid_, _ in (o['b'] or []) if k == 'p' and pid_ in pays_}
    exact_twin = twin_of and '(differs' not in (x['Remark'] or '')
    if re.search(r'Agency receipt IC/|wrong agency', ref_txt, re.I):
        v, why = 'NOT VALID - delete in Odoo', ('Posted by the Odoo intercompany module (agency receipt or its reversal); '
                                                 'PGRE has no such entry.')
    elif exact_twin:
        v, why = 'NOT VALID - delete in Odoo', 'Second copy: %s' % re.sub(r';.*', '', x['Remark']).strip() + '.'
        if other:
            why += ' Its bank/cash movement is carried by Odoo %s.' % ', '.join(other[:3])
    elif o['type'] == 'in_refund' and rec_bills and all(norm(n) in pg_posted_name[c] for n in rec_bills) \
            and norm(o['name']) not in pg_posted_name[c]:
        v, why = 'NOT VALID - delete in Odoo', ('Vendor refund that reverses %s; PGRE keeps that bill posted and has no refund, '
                                                 'so in Odoo the bill is cancelled out while in PGRE it stands.' % ', '.join(rec_bills))
    elif bank_lines and other:
        v, why = 'NOT VALID - delete in Odoo', ('Its bank movement is already carried by Odoo %s (same account, amount and '
                                                 'date); this is a second copy.' % ', '.join(other[:3]))
    elif bank_lines and real_bank and cat in ('Likely duplicate in Odoo', 'Same number as a PGRE entry Odoo already holds'):
        v = 'VALID - keep (only Odoo copy of a real bank movement)'
        why = 'The bank shows this movement and no other Odoo entry carries it.'
        if twin_of:
            keep_twin[twin_of.group(1)] = x['Odoo entry']
            why += ' The other Odoo copy (%s) is the one to delete; this one stands for PGRE %s.' % (
                twin_of.group(1), re.search(r'PGRE (\S+)', x['Remark']).group(1))
    elif cat == 'Cancelled in PGRE, kept in Odoo':
        v, why = 'NOT VALID - delete in Odoo', 'PGRE cancelled the record it was copied from' + (
            '; the bank shows the movement, so check where PGRE re-booked it.' if real_bank else '; no bank movement behind it.')
        if real_bank:
            v = 'CHECK - PGRE cancelled it but the bank shows the money'
    elif cat == 'Draft in PGRE, posted in Odoo':
        v, why = 'NOT VALID yet - set to draft in Odoo (mirror PGRE)', 'PGRE has it only as a draft' + (
            '; the bank shows the money, so PGRE should post it.' if real_bank else '; no bank movement found.')
    elif cat == 'PGRE payment without a journal entry' and 'canceled' in pay_state:
        v, why = 'NOT VALID - delete in Odoo', 'PGRE cancelled the payment it was copied from (no journal entry in PGRE).'
    elif cat == 'PGRE payment without a journal entry':
        v, why = 'CHECK - Finance', 'PGRE keeps the payment (state %s) without a journal entry; confirm it in PGRE.' % '/'.join(pay_state)
    elif bt and not wr:
        v, why = 'NOT VALID - delete in Odoo', '%s; with the other items fixed, removing it brings every touched balance to PGRE.' % cat
    elif wr:
        v, why = 'CHECK - Finance', 'Removing it moves balances away from PGRE even with the other items fixed (%s).' % '; '.join(tx[:2])
    else:
        v, why = 'NOT VALID - delete in Odoo', '%s; no balance effect.' % cat
    if v.startswith('NOT VALID'):
        removed.add(oid)
    out[id(x)] = dict(x, Verdict=v, Reason=why, Effect='removal: %d cells closer, %d further' % (bt, wr),
                      **{k: e[k] for k in ('Bank', 'Refs', 'Recon')})

# pass 2: pairs and PGRE only, against Odoo with the rejected entries removed
B2 = defaultdict(float, cell_o)
for x in work:
    if x['Side'] == 'Odoo only' and x['Odoo id'] in removed:
        apply(B2, co_of(x), lo_(x['Odoo id']), [])
    elif x['Side'] == 'PGRE only':
        apply(B2, co_of(x), [], lp_(x['PGRE id']))
for x in work:
    if x['Side'] == 'Odoo only':
        continue
    c = co_of(x); cat = x['Category']; e = evidence(x); m = pm[x['PGRE id']]
    pg_bank_ok = any(h for _, _, h in e['bp']) or bool(e['ml'])
    flag = [h for h in e['rf'] if re.search(r'cancel|revers|duplicate|wrong', h, re.I) and not re.search(r'DO NOT CANCEL|NO ENTRY', h)]
    if x['Side'] == 'PGRE only':
        bt, wr, tx = effect(B2, c, [], lp_(m['id']))
        rk = cref(m['ref'])
        same_doc = [n for n, amt in od_ref[(c, rk)] if abs(amt - (x['PGRE amount'] or 0)) < 0.01] if rk else []
        drafts = [i_ for i_, amt in od_draft[(c, rk)] if abs(amt - (x['PGRE amount'] or 0)) < 0.01] if rk else []
        twins_pg = [p_ for p_ in pg_same[(c, m['date'], tuple(sorted(pl[m['id']])))] if p_ != m['id']]
        if twins_pg:
            v, why = 'CHECK - Finance (possible duplicate in PGRE)', ('PGRE holds an identical entry %s (same day, lines and '
                     'amount) which Odoo already has; not copied (owner rule: no duplicates).' % ', '.join(pm[p_]['name'] for p_ in twins_pg))
        elif same_doc:
            v, why = 'No action - already in Odoo', 'Odoo holds the same document as %s (same reference and amount).' % ', '.join(same_doc)
        elif drafts:
            v, why = 'VALID - post the Odoo draft', 'Odoo holds it as a draft (id %s) with the same reference and amount; post it.' % drafts[0]
        elif cat == 'In Odoo but not posted':
            v, why = 'VALID - copy to Odoo (replaces a different cancelled Odoo entry)', (
                'Odoo has only a cancelled entry under this number with other content; copy the PGRE entry.')
        elif flag:
            v, why = 'CHECK - Finance', 'Posted in PGRE but a report flags it: ' + '; '.join(flag)[:200]
        else:
            v, why = 'VALID - copy to Odoo', 'Posted in PGRE%s; no report flags it.' % (' and the bank shows it' if pg_bank_ok else '')
        out[id(x)] = dict(x, Verdict=v, Reason=why, Effect='copy: %d cells closer, %d further' % (bt, wr),
                          **{k: e[k] for k in ('Bank', 'Refs', 'Recon')})
        continue
    oid = x['Odoo id']; o = O[oid]
    bt, wr, tx = effect(B2, c, lo_(oid), lp_(m['id']))
    od_scope = {(sc, b) for sc, b, h in e['bo']}
    missing = [(sc, b) for sc, b, h in e['bp'] if (sc, b) not in od_scope]
    other = sorted({O[j]['name'] for sc, b in missing for j in carriers(oid, m['date'], sc, b, removed)})
    dd = d10(o['date'], m['date'])
    sign_rev = Counter((a, b) for _, a, b in lo_(oid)) == Counter((a, -b) for _, a, b in lp_(m['id']))
    is_cust = o['type'] in ('out_invoice', 'out_refund') and m['move_type'] in ('out_invoice', 'out_refund')
    admin_fee = o['type'] == 'out_invoice' and any('admin fee' in a for _, a, _ in lo_(oid)) and abs((x['Odoo amount'] or 0) - 5250) < 0.01
    if sign_rev:
        v, why = 'VALID entry - signs reversed in Odoo, correct to PGRE', ('Odoo has every line with the opposite sign; '
                                                                         'the PGRE narration and lines are the right direction.')
    elif admin_fee:
        v, why = 'VALID - keep Odoo (owner fee rule)', ('PRY admin fee 5,250 incl. VAT per the owner rule of 18 Nov; '
                                                         'PGRE still bills 3,000.')
    elif is_cust and abs(x['Odoo amount'] or 0) not in pg_amts[c]:
        v, why = 'CHECK - owner', ('Same number, different document: Odoo %s (%s) appears nowhere in PGRE; PGRE %s is %s. '
                                   'Under the 2 Dec rule the Odoo one goes and the PGRE one is copied.'
                                   % (x['Odoo entry'], money(x['Odoo amount'] or 0), m['name'], money(x['PGRE amount'] or 0)))
    elif is_cust and re.search(r"'sales account' in Odoo, '(admin fee|dld fee|oqood)", x['Remark'] or ''):
        v, why = 'VALID - keep Odoo (owner fee rule)', 'Fee on Sales Account per the owner rule (fees stay on Sales Account, no VAT); PGRE books it on its fee account.'
    elif is_cust and ('lines:' in (x['Remark'] or '') or 'account:' not in (x['Remark'] or '')):
        v, why = 'No action - installment invoices (owner rule)', ('Two different installment invoices that share a number; '
                                                                    'Odoo bills on its own schedule (owner rule 13 Nov).')
    elif x['Odoo entry'] in keep_twin:
        v, why = 'NOT VALID copy - delete in Odoo', 'Odoo %s carries PGRE %s with the bank line; this copy lacks it.' % (
            keep_twin[x['Odoo entry']], m['name'])
    elif other:
        v, why = 'NOT VALID copy - delete in Odoo', 'PGRE %s bank movement is already carried by Odoo %s.' % (m['name'], ', '.join(other))
    else:
        what = {'Same entry, booked to a different account': 'move the Odoo line to the PGRE account',
                'Same entry, date differs': 'set the Odoo date to the PGRE date',
                'Same entry, amounts or lines differ': 'correct the Odoo lines to PGRE'}[cat]
        v = 'VALID entry - ' + what
        why = 'Same transaction in both%s.' % ('; PGRE side confirmed by the bank' if pg_bank_ok else '')
        if cat == 'Same entry, amounts or lines differ':
            why += ' PGRE changed it after Odoo copied it (the sync never re-copies edits).'
        if is_cust and dd:
            v = 'VALID entry - move the Odoo line to the PGRE account (keep Odoo date)'
            why += ' Date: keep the Odoo date, installments follow the Odoo schedule (owner rule).'
        if wr and not bt and not pg_bank_ok:
            v, why = 'CHECK - Finance', 'Correcting it to PGRE moves balances away (%s).' % '; '.join(tx[:2])
    if flag and not v.startswith('NOT'):
        why += ' Reports: ' + '; '.join(flag)[:200]
    out[id(x)] = dict(x, Verdict=v, Reason=why, Effect='fix: %d cells closer, %d further' % (bt, wr),
                      **{k: e[k] for k in ('Bank', 'Refs', 'Recon')})
out = [out.get(id(x)) or dict(x, Verdict='As decided', Reason=x['Action'], Bank='', Refs='', Recon='', Effect='')
       for x in items]

# ---- workbook
COLS = ['No', 'Company', 'Side', 'Category', 'Verdict', 'Reason', 'Odoo entry', 'Odoo date', 'Odoo amount', 'PGRE entry',
        'PGRE date', 'PGRE amount', 'Partner', 'Reference', 'Remark', 'Bank', 'Refs', 'Recon', 'Effect', 'Odoo lines',
        'PGRE lines', 'Created on', 'Created by', 'Odoo id', 'PGRE id']
HD = {'Bank': 'Bank evidence', 'Refs': 'Reports referring to it', 'Recon': 'Odoo reconciled with', 'Effect': 'Balance effect of the fix'}
W = {'Category': 30, 'Verdict': 34, 'Reason': 60, 'Remark': 60, 'Bank': 60, 'Refs': 50, 'Recon': 40, 'Effect': 50,
     'Odoo lines': 50, 'PGRE lines': 50, 'Partner': 24, 'Reference': 24, 'Odoo entry': 20, 'PGRE entry': 20}
fill, bold = PatternFill('solid', fgColor='203068'), Font(bold=True, color='FFFFFF')
VC = {'NOT': 'FDE2E2', 'VALID': 'E2F5E6', 'CHECK': 'FFF4CC', 'As ': 'EEF1F6'}
wb = openpyxl.Workbook()
s = wb.active; s.title = 'SUMMARY'


def sheet(ws, data):
    ws.append([HD.get(c, c) for c in COLS])
    for j, c in enumerate(COLS, 1):
        ws.cell(1, j).fill, ws.cell(1, j).font = fill, bold
        ws.column_dimensions[openpyxl.utils.get_column_letter(j)].width = W.get(c, 12)
    for n, r in enumerate(data, 1):
        ws.append([n] + [r.get(c) for c in COLS[1:]])
        col = next((v for k, v in VC.items() if r['Verdict'].startswith(k)), None)
        if col:
            ws.cell(n + 1, 5).fill = PatternFill('solid', fgColor=col)
    for row in ws.iter_rows(min_row=2):
        for j in (9, 12):
            row[j - 1].number_format = '#,##0.00'
        for j in (6, 15, 16, 17, 19):
            row[j - 1].alignment = Alignment(wrap_text=True, vertical='top')
    ws.freeze_panes = 'G2'; ws.auto_filter.ref = ws.dimensions


s.append(['Odoo vs PGRE: entry-by-entry verdict on every unreconciled item, 2 Dec 2026'])
s['A1'].font = Font(bold=True, size=13)
s.append(['Checked against: PG Funds bank rows (validated 31-Oct proof), November bank statements, the 19-Nov bank-rec match '
          'log, correction register v3, cancel recheck, JV list, 31-Oct bank rec items, Nov reconciling items, Odoo reconciliations, '
          'and the month balance effect of each fix.'])
s.append([])
s.append(['Verdict', 'Items', 'Odoo amount', 'PGRE amount'])
for cc in s[4]:
    cc.fill, cc.font = fill, bold
agg = defaultdict(lambda: [0, 0.0, 0.0])
for r in out:
    a = agg[r['Verdict']]; a[0] += 1; a[1] += r['Odoo amount'] or 0; a[2] += r['PGRE amount'] or 0
for k, (n, x1, y1) in sorted(agg.items(), key=lambda kv: -kv[1][0]):
    s.append([k, n, round(x1, 2), round(y1, 2)])
s.append(['Total', len(out)])
for row in s.iter_rows(min_row=5):
    for j in (3, 4):
        row[j - 1].number_format = '#,##0.00'
s.column_dimensions['A'].width = 55
for c_ in 'BCD':
    s.column_dimensions[c_].width = 16
work = [r for r in out if r['Verdict'] != 'As decided']
sheet(wb.create_sheet('TO ACT (%d)' % len(work)), work)
sheet(wb.create_sheet('ALL (%d)' % len(out)), out)
wb.save(OUT)
for k, (n, x1, y1) in sorted(agg.items(), key=lambda kv: -kv[1][0]):
    print('%-55s %4d  odoo %15s  pgre %15s' % (k, n, money(x1), money(y1)))
print('->', OUT)
