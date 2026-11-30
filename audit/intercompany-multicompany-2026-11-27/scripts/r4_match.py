"""R4 line-level reconciliation, Odoo 19 (R1 clone) vs PGRE, per company and account NAME (owner rule: pair by name).
Usage: python r4_match.py <workdir from r4_fetch.py>. Writes evidence/r4_*.csv and prints the summary.

Match passes (each line used once):
  A BOUND     Odoo move bound to a PGRE move: line pairs with that move's line of the same account name and amount
  B EXACT     same company, account name, date and amount
  X WRONG_CO  same account name, date and amount, but booked in another company than PGRE's
  D DUP       unmatched Odoo line whose exact key (company, name, date, amount) was already matched: an extra copy
              (owner rule 19 Nov: a duplicate only if PGRE has fewer such lines)
  C DATE      same company, account name and amount, date within 7 days (flagged)
Left over: Odoo ODOO_SCHEDULE (instalment invoices from the Odoo schedule: owner rule, Odoo leads), SGC_ONLY;
PGRE PGRE_INVOICE (PGRE's advance instalment invoices, not copied), MISSING.
Move decisions: KEEP, CANCEL_DUP (every line an extra copy), MOVE_CO (posted in the wrong company), COPY_FROM_PGRE,
REVIEW (mixed). The decisions are then replayed per company and account name against PGRE at 31 Oct and live.
"""
import collections, csv, datetime as dt, json, re, sys

W = sys.argv[1]
EV = sys.argv[2] if len(sys.argv) > 2 else r'C:\Parkgroup Data\audit\intercompany-multicompany-2026-11-27\evidence'
CUT = '2026-10-31'
PG2SGC = {1: 64, 2: 58, 3: 65, 4: 66, 5: 67, 6: 1, 7: 68}
norm = lambda s: re.sub(r'[^a-z0-9]', '', (s or '').lower())
D = lambda s: dt.date.fromisoformat(s)

pg = json.load(open(f'{W}/pgre_lines.json'))
pacc = pg['acc']
P = []   # dict per PGRE line
for i, pc, aid, d, bal, mid, mname, partner, label, jn in pg['lines']:
    a = pacc.get(f'{pc}:{aid}', ['?', '', ''])
    P.append(dict(id=i, co=PG2SGC[pc], nm=norm(a[0]), acc=a[0], code=a[1], type=a[2], date=d, bal=bal, move=mid,
                  mname=mname, partner=partner or '', label=label or '', journal=jn or '', st=None, peer=None))
S = []
for r in csv.reader(open(f'{W}/sgc_lines.csv', encoding='utf-8')):
    S.append(dict(id=int(r[0]), co=int(r[1]), aid=int(r[2]), acc=r[3], nm=norm(r[3]), code=r[4], type=r[5], date=r[6],
                  bal=float(r[7]), move=int(r[8]), mname=r[9], partner=r[10], pgre_move=int(r[11]), mtype=r[12],
                  contract=int(r[13]), cdate=r[14], journal=r[15], ref=r[16], label=r[17], payment=r[18] == 't', reversed=int(r[19]), sold=int(r[20]), origin=r[21], pay=int(r[22]), pgre_pay=int(r[23]), project=r[24],
                  st=None, peer=None))
print('lines PGRE', len(P), 'Odoo', len(S))


def pair(s, p, st):
    s['st'] = p['st'] = st
    s['peer'], p['peer'] = p['id'], s['id']


# A: bound moves
pby_move = collections.defaultdict(list)
for p in P:
    pby_move[p['move']].append(p)
for s in S:
    if s['pgre_move']:
        for p in pby_move.get(s['pgre_move'], []):
            if p['st'] is None and p['nm'] == s['nm'] and abs(p['bal'] - s['bal']) < 0.005:
                pair(s, p, 'BOUND' if p['co'] == s['co'] else 'WRONG_CO')
                break


def run(key_s, key_p, st, cond=lambda s, p: True):
    idx = collections.defaultdict(list)
    for p in P:
        if p['st'] is None:
            idx[key_p(p)].append(p)
    for s in S:
        if s['st'] is None:
            for p in idx.get(key_s(s), []):
                if p['st'] is None and cond(s, p):
                    pair(s, p, st)
                    break


# prefer the same partner first, then any
run(lambda s: (s['co'], s['nm'], s['date'], s['bal'], s['partner']), lambda p: (p['co'], p['nm'], p['date'], p['bal'], p['partner']), 'EXACT')
run(lambda s: (s['co'], s['nm'], s['date'], s['bal']), lambda p: (p['co'], p['nm'], p['date'], p['bal']), 'EXACT')
run(lambda s: (s['nm'], s['date'], s['bal']), lambda p: (p['nm'], p['date'], p['bal']), 'WRONG_CO', lambda s, p: s['co'] != p['co'])
matched_keys = {}
for p in P:
    if p['st']:
        matched_keys.setdefault((p['co'], p['nm'], p['date'], p['bal']), p)
pline = {p['id']: p for p in P}
for s in S:
    if s['st'] is None and (k := (s['co'], s['nm'], s['date'], s['bal'])) in matched_keys:
        s['st'], s['dup_of'] = 'DUP', matched_keys[k]['move']

# F: inside a move that matched PGRE, an unmatched line pairs with a line of the same PGRE move and amount on
# another account -> ACCOUNT_DIFF (fix = put the line on PGRE's account, CORR003 route). In an extra copy -> DUP.
by_smove = collections.defaultdict(list)
for s in S:
    by_smove[s['move']].append(s)
for m, ls in by_smove.items():
    peers = {pline[l['peer']]['move'] for l in ls if l['peer']} | {l['dup_of'] for l in ls if l.get('dup_of')}
    if not peers:
        continue
    for s in ls:
        if s['st'] is not None:
            continue
        for pm in peers:
            hit = [p for p in pby_move[pm] if abs(p['bal'] - s['bal']) < 0.005]
            free = [p for p in hit if p['st'] is None]
            if any(l.get('dup_of') for l in ls) and hit and not any(l['peer'] for l in ls):
                s['st'], s['dup_of'] = 'DUP', pm
                break
            if free:
                pair(s, free[0], 'ACCOUNT_DIFF')
                break
run(lambda s: (s['co'], s['nm'], s['bal']), lambda p: (p['co'], p['nm'], p['bal']), 'DATE',
    lambda s, p: abs((D(s['date']) - D(p['date'])).days) <= 7)
for s in S:
    if s['st'] is None:
        s['st'] = 'SGC_ONLY'
# only PGRE's advance INSTALMENT invoices are left out (owner rule); fee and commission invoices are copied
pmove_has_inv = {p['move'] for p in P if p['type'] == 'asset_receivable' and p['bal'] > 0
                 and p['journal'].lower().startswith(('customer inv', 'sales', 'invoice')) and re.search(r'install', p['mname'] + ' ' + p['label'], re.I)}
for p in P:
    if p['st'] is None:
        p['st'] = 'PGRE_INVOICE' if p['move'] in pmove_has_inv else 'MISSING'

# ---------------------------------------------------------------- move decisions
# Owner rules: Odoo mirrors PGRE (CRM + accounting), except instalment invoicing follows Odoo's schedule.
pstate = json.load(open(f'{W}/pgre_bound_state.json'))['state']
smoves, pmoves = collections.defaultdict(list), collections.defaultdict(list)
for s in S:
    smoves[s['move']].append(s)
for p in P:
    pmoves[p['move']].append(p)
reversed_ids = {ls[0]['reversed'] for ls in smoves.values() if ls[0]['reversed']}
MATCH = {'BOUND', 'EXACT', 'DATE'}
dec_s = {}
for m, ls in smoves.items():
    h, st = ls[0], {l['st'] for l in ls}
    text = ' '.join([h['ref'], h['origin']] + [l['label'] for l in ls])
    schedule = h['mtype'] in ('out_invoice', 'out_refund') and (h['contract'] or h['sold'] or re.search(r'install', text, re.I))
    if h['pgre_move'] and pstate.get(str(h['pgre_move'])) != 'posted':
        d = 'CANCEL_PGRE_NOT_POSTED'             # PGRE cancelled, deleted or un-posted its source entry
    elif st <= MATCH:
        d = 'KEEP'
    elif st <= MATCH | {'ACCOUNT_DIFF'}:
        d = 'FIX_ACCOUNT'                        # put the differing lines on PGRE's account (CORR003 route)
    elif schedule:
        d = 'KEEP_ODOO_SCHEDULE'
    elif h['reversed'] or m in reversed_ids:
        d = 'KEEP_REVERSAL_PAIR'                 # an entry and its reversal: net zero, audit trail kept
    elif st == {'DUP'}:
        d = 'CANCEL_DUP'
    elif st <= {'WRONG_CO', 'ACCOUNT_DIFF'}:
        d = 'MOVE_CO'                            # cancel here; PGRE's entry is copied into the right company
    elif h['pgre_move']:
        d = 'RESYNC'                             # bound, but PGRE changed the entry after the sync copied it
    elif h['cdate'] == '2026-10-09':
        d = 'CANCEL_MIG_BUNDLE'                  # 9 Oct migration entry whose PGRE content the sync copies carry
    elif st & (MATCH | {'DUP', 'ACCOUNT_DIFF', 'WRONG_CO'}):
        d = 'REPLACE'                            # unbound, partly PGRE content: cancel, copy PGRE's entry
    else:
        d = 'REVIEW_ODOO_ONLY'                   # no PGRE content at all and no rule that keeps it
    if d in ('KEEP', 'FIX_ACCOUNT') and any(l['peer'] and pline[l['peer']]['date'] != l['date'] for l in ls):
        d = 'FIX_DATE' if d == 'KEEP' else d + '+DATE'   # the sync posted it on another date than PGRE's
    dec_s[m] = d

# second pass, needs the first pass: Odoo payments bound to a PGRE payment whose own PGRE entry is already carried
# by other kept Odoo entries are the 13 Oct / 21 Nov double import (payment AND entry copied) -> cancel the payment copy
paymove = json.load(open(f'{W}/pgre_bound_state.json'))['paymove']
sline = {s['id']: s for s in S}
KEPT = {'KEEP', 'FIX_ACCOUNT', 'FIX_DATE', 'FIX_ACCOUNT+DATE', 'KEEP_ODOO_SCHEDULE'}
for m, ls in smoves.items():
    h = ls[0]
    if h['ref'].startswith('AR-MIG-'):
        dec_s[m] = 'REVERSE_AR_PLUG'            # 23 Nov manual AR adjustment JV, not in PGRE; it offsets the duplicates cancelled here
        continue
    if h['ref'].startswith('Agency receipt IC/'):
        dec_s[m] = 'REVERSE_AGENCY'             # owner 27 Nov: handle IC/00009 + IC/00039 with the AR-MIG adjustment in P2 (now)
        continue
    if not h['pgre_pay'] or dec_s[m] in KEPT:
        continue
    pm, pst = paymove.get(str(h['pgre_pay']), [None, None])
    if pst in ('draft', 'canceled', 'cancel', 'rejected') or not pm:
        dec_s[m] = 'CANCEL_PGRE_NOT_POSTED'
    elif pmoves.get(pm) and all(l['peer'] is not None and sline[l['peer']]['move'] != m and dec_s[sline[l['peer']]['move']] in KEPT
                                for l in pmoves[pm]):
        dec_s[m] = 'CANCEL_DUP_PAYMENT'
    else:
        dec_s[m] = 'RESYNC'

# company of Odoo-schedule instalment invoices: the project's legal owner (sgc_legal_entity map, = PGRE's placement)
OWNER = {'Park Beach Residence I': 65, 'Park Beach Residence II': 66, 'Park Golf Views': 67, 'Park Residency': 1}
ar = lambda ls: [l for l in ls if l['type'] == 'asset_receivable']
twins = collections.defaultdict(list)          # (company, partner, AR amount) -> kept invoice moves
for m, ls in smoves.items():
    if ls[0]['mtype'] in ('out_invoice', 'out_refund') and dec_s[m] in KEPT:
        for l in ar(ls):
            twins[(l['co'], l['partner'], l['bal'])].append(m)
used_twin = set()
move_to = {}
for m, ls in smoves.items():
    h = ls[0]
    own = OWNER.get(h['project'])
    if dec_s[m] != 'KEEP_ODOO_SCHEDULE' or not own or own == h['co']:
        continue
    t = [x for l in ar(ls) for x in twins.get((own, l['partner'], l['bal']), []) if x not in used_twin]
    if t:
        used_twin.add(t[0])
        dec_s[m] = 'CANCEL_DUP_WRONG_CO'        # the owner company already holds this instalment
    else:
        dec_s[m] = 'MOVE_TO_OWNER'              # only copy: re-raise in the owner company, cancel here
        move_to[m] = own
CANCEL = {'CANCEL_PGRE_NOT_POSTED', 'CANCEL_DUP', 'MOVE_CO', 'RESYNC', 'CANCEL_MIG_BUNDLE', 'REPLACE', 'CANCEL_DUP_PAYMENT',
          'CANCEL_DUP_WRONG_CO', 'REVERSE_AR_PLUG', 'REVERSE_AGENCY'}
sline = {s['id']: s for s in S}


def decide_pgre(review_cancelled):
    gone = CANCEL | ({'REVIEW_ODOO_ONLY'} if review_cancelled else set())
    out = {}
    for m, ls in pmoves.items():
        cov = [l['peer'] is not None and l['st'] not in ('MISSING', 'PGRE_INVOICE') and dec_s[sline[l['peer']]['move']] not in gone for l in ls]
        if all(cov):
            out[m] = 'OK'
        elif any(l['st'] == 'PGRE_INVOICE' for l in ls) and not any(cov):
            out[m] = 'NOT_COPIED_ODOO_SCHEDULE'  # PGRE's advance instalment invoice: Odoo's schedule leads
        elif not any(cov):
            out[m] = 'COPY_FROM_PGRE'
        else:
            out[m] = 'PARTIAL'                   # some lines live on kept Odoo entries, the rest would be copied alone
    return out


def bal(rows, cut):
    out = collections.defaultdict(float)
    for r in rows:
        if not cut or r['date'] <= CUT:
            out[(r['co'], r['nm'])] += r['bal']
    return out


def replay(review_cancelled):
    dp = decide_pgre(review_cancelled)
    gone = CANCEL | ({'REVIEW_ODOO_ONLY'} if review_cancelled else set())
    fixed = lambda s: dict(s, nm=pline[s['peer']]['nm'], date=s['date'] if dec_s[s['move']] == 'KEEP_ODOO_SCHEDULE' else pline[s['peer']]['date']) if s['peer'] else s
    rows = [dict(fixed(s), co=move_to.get(s['move'], s['co'])) for s in S if dec_s[s['move']] not in gone]
    for m, d in dp.items():
        if d == 'COPY_FROM_PGRE':
            rows += pmoves[m]
        elif d == 'PARTIAL':    # copy only the uncovered lines in the replay, so the residual shows only true partials
            rows += [l for l in pmoves[m] if not (l['peer'] is not None and l['st'] not in ('MISSING', 'PGRE_INVOICE')
                                                 and dec_s[sline[l['peer']]['move']] not in gone)]
    return dp, rows


dec_p, after_rows = replay(True)
dec_p_keep, after_keep = replay(False)
names = {}
for r in P + S:
    names.setdefault((r['co'], r['nm']), (r['acc'], r['type']))
groups = sorted(names)
res = []
for cut in (True, False):
    pb, sb, ab, ak = bal(P, cut), bal(S, cut), bal(after_rows, cut), bal(after_keep, cut)
    for k in groups:
        res.append(dict(when='31oct' if cut else 'live', company=k[0], account=names[k][0], type=names[k][1],
                        pgre=round(pb[k], 2), odoo=round(sb[k], 2), diff_now=round(sb[k] - pb[k], 2),
                        odoo_after=round(ab[k], 2), diff_after=round(ab[k] - pb[k], 2),
                        diff_if_review_kept=round(ak[k] - pb[k], 2)))

# ---------------------------------------------------------------- write evidence
with open(f'{EV}/r4_sgc_lines.csv', 'w', newline='', encoding='utf-8') as fh:
    w = csv.writer(fh)
    w.writerow(['line', 'company', 'account', 'date', 'balance', 'move', 'move_name', 'partner', 'status', 'pgre_line', 'move_decision',
                'bound_pgre_move', 'move_type', 'journal', 'created', 'ref'])
    for s in S:
        w.writerow([s['id'], s['co'], s['acc'], s['date'], s['bal'], s['move'], s['mname'], s['partner'], s['st'], s['peer'],
                    dec_s[s['move']], s['pgre_move'], s['mtype'], s['journal'], s['cdate'], s['ref'][:120]])
with open(f'{EV}/r4_pgre_lines.csv', 'w', newline='', encoding='utf-8') as fh:
    w = csv.writer(fh)
    w.writerow(['pgre_line', 'odoo_company', 'account', 'date', 'balance', 'pgre_move', 'pgre_move_name', 'partner', 'status',
                'odoo_line', 'move_decision', 'journal', 'label'])
    for p in P:
        w.writerow([p['id'], p['co'], p['acc'], p['date'], p['bal'], p['move'], p['mname'], p['partner'], p['st'], p['peer'],
                    dec_p[p['move']], p['journal'], p['label'][:120]])
with open(f'{EV}/r4_groups.csv', 'w', newline='', encoding='utf-8') as fh:
    w = csv.DictWriter(fh, fieldnames=list(res[0]))
    w.writeheader()
    w.writerows(res)

print('Odoo line status', dict(collections.Counter(s['st'] for s in S)))
print('PGRE line status', dict(collections.Counter(p['st'] for p in P)))
print('Odoo move decisions', dict(collections.Counter(dec_s.values())))
print('PGRE move decisions', dict(collections.Counter(dec_p.values())))
for when in ('31oct', 'live'):
    rs = [r for r in res if r['when'] == when]
    now = sum(1 for r in rs if abs(r['diff_now']) < 0.01)
    aft = sum(1 for r in rs if abs(r['diff_after']) < 0.01)
    kept = sum(1 for r in rs if abs(r['diff_if_review_kept']) < 0.01)
    print(f'{when}: groups {len(rs)} | equal now {now} | after decisions {aft} | if REVIEW_ODOO_ONLY kept {kept}')
print('PGRE move decisions if REVIEW kept', dict(collections.Counter(dec_p_keep.values())))
