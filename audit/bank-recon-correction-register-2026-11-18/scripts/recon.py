"""Entry-level correction engine over the 17-Nov bank rec snapshot (read-only, no Odoo writes).

Every unmatched Odoo bank line and every unmatched statement line gets exactly one action,
each backed by the evidence rule that produced it. Rules run strongest-evidence first and
consume what they use, so nothing is corrected twice.
"""
import pickle, re, itertools, sys, os
import pandas as pd

d = pickle.load(open(sys.argv[1] if len(sys.argv) > 1 else 'rep.pkl', 'rb'))
S = d['stmt'].copy(); O = d['odoo'].copy()
S['Date'] = pd.to_datetime(S['Date'], errors='coerce'); O['Date'] = pd.to_datetime(O['Date'], errors='coerce')
S = S.rename(columns={'Match status':'ms','GL group':'glg','Sheet row':'row'}); O = O.rename(columns={'Match status':'ms'})
S['sid'] = range(len(S)); O['oid'] = range(len(O))
S['amt'] = S['Amount (AED)'].astype(float).round(2)
O['amt'] = O['Balance (AED)'].astype(float).round(2)
O['move'] = O['Entry no.'].astype(str).str.extract(r'^\s*(\S+)')[0]
O['label'] = O['Entry no.'].astype(str).str.extract(r'\((.*)\)\s*$')[0].fillna('')

S_UN = {'NOT IN ODOO', 'POSSIBLE AMOUNT DIFF', 'NO DATE'}
O_UN = {'MANUAL VOUCHER (NO STATEMENT)', 'POSSIBLE DUPLICATE (ODOO)', 'ODOO ONLY (NO STATEMENT)',
        'ODOO PAYMENT ONLY', 'POSSIBLE WRONG ACCOUNT'}
S['open'] = S['ms'].isin(S_UN)
O['open'] = O['ms'].isin(O_UN)
S['legacy'] = S['ms'].eq('PRE-ODOO (LEGACY)')

def grp(text):
    t = str(text).lower()
    if 'retention' in t or 'retension' in t: return 'RET'
    if 'charge' in t or 'vat' in t or 'fee' in t and 'bank' in t: return 'CHG'
    if 'collection' in t or 'received from customer' in t or 'payment received' in t or 'installment' in t or 'instalment' in t or 'down payment' in t or 'booking' in t: return 'COLL'
    return 'OTH'
S['g'] = (S['glg'].astype(str) + ' ' + S['Description'].astype(str)).map(grp)
O['g'] = O['label'].map(grp)

# matched statement line -> Odoo moves it is matched to (from the report's own match column)
S['matched_to'] = S['Matched Odoo entry'].astype(str).str.findall(r'([A-Z][A-Za-z0-9]*/\d{4}/(?:\d{2}/)?\d{3,5})')
stmt_start = S.groupby('Account')['Date'].min()

acts = []          # one dict per action row
used_s, used_o = set(), set()

def add(kind, conf, o_ids=(), s_ids=(), effect=0.0, reason='', evidence='', entry='', rule='', acct=None):
    acct = acct or (O.loc[list(o_ids)[0], 'Account'] if len(o_ids) else S.loc[list(s_ids)[0], 'Account'])
    acts.append(dict(acct=acct, kind=kind, conf=conf, o_ids=list(o_ids), s_ids=list(s_ids), effect=round(effect, 2),
                     reason=reason, evidence=evidence, entry=entry, rule=rule))
    used_o.update(o_ids); used_s.update(s_ids)

def srow(i):
    r = S.loc[i]; dt = 'no date' if pd.isna(r.Date) else f"{r.Date:%d-%b-%Y}"
    return f"stmt row {int(r['row'])} {dt} {r.amt:,.2f} {str(r.Description)[:40]}"
def orow(i):
    r = O.loc[i]; return f"{r.move} {r.Date:%d-%b-%Y} {r.amt:,.2f}"

def subset(cands, target, tol=0.01, maxn=22):
    """Meet-in-the-middle exact subset sum over (id, amount) pairs; returns ids or None (needs >=2 items)."""
    cands = cands[:maxn]
    if len(cands) < 2: return None
    h = len(cands) // 2; L, R = cands[:h], cands[h:]
    def sums(part):
        out = {}
        for k in range(len(part) + 1):
            for c in itertools.combinations(part, k):
                out.setdefault(round(sum(a for _, a in c), 2), c)
        return out
    rs = sums(R)
    for k in range(len(L) + 1):
        for c in itertools.combinations(L, k):
            need = round(target - sum(a for _, a in c), 2)
            for delta in (0.0, 0.01, -0.01) if tol >= 0.01 else (0.0,):
                m = rs.get(round(need + delta, 2))
                if m is not None and len(c) + len(m) >= 2:
                    return [i for i, _ in c + m]
    return None

def o_open(acc=None):
    q = O[O.open & ~O.oid.isin(used_o)]
    return q if acc is None else q[q.Account == acc]
def s_open(acc=None):
    q = S[S.open & ~S.sid.isin(used_s)]
    return q if acc is None else q[q.Account == acc]


# ---------- R0c: opening balance - pre-Odoo statement history carried into Odoo by one voucher on go-live day
for acc, leg in S[S.legacy].groupby('Account'):
    o0 = O[O.Account == acc].Date.min(); bal = round(leg.amt.sum(), 2)
    c = O[(O.Account == acc) & O.open & ((O.Date - o0).dt.days <= 3) & (O.amt * bal > 0)]
    c = c.assign(d=(c.amt - bal).abs()).sort_values('d')
    if len(c) and c.d.iloc[0] <= max(1.0, abs(bal) * 0.02):
        v = c.iloc[0]; diff = round(bal - v.amt, 2)
        add('KEEP' if abs(diff) < 0.01 else 'AMEND', 'PROVEN' if abs(diff) <= 1 else 'NEEDS DOCUMENT', [v.oid], list(leg.sid), diff,
            reason=f"Opening balance: {v.move} on the first Odoo day carries the pre-Odoo bank balance ({len(leg)} legacy statement "
                   f"lines, {leg.Date.min():%d-%b-%Y}..{leg.Date.max():%d-%b-%Y}). It is not an unsupported voucher."
                   + (f" It differs from the bank by {diff:,.2f}." if abs(diff) >= 0.01 else ''),
            evidence=f"statement balance before go-live {bal:,.2f} vs {orow(v.oid)}",
            entry=('No entry. Reconcile the voucher to the legacy lines.' if abs(diff) < 0.01 else
                   f"Amend {v.move} by {diff:,.2f} so the opening balance equals the bank ({bal:,.2f}), or find the {abs(diff):,.2f} "
                   f"item it absorbed."), rule='R0c opening balance')
    else:
        add('RECORD', 'NEEDS DOCUMENT', [], list(leg.sid), bal,
            reason=f"Pre-Odoo bank balance ({len(leg)} lines before go-live) was never brought into Odoo.",
            evidence=f"statement balance before {o0:%d-%b-%Y}: {bal:,.2f}",
            entry=f"Opening balance entry {bal:,.2f}: Dr bank / Cr opening balance equity (or the source account).",
            rule='R0c opening balance')


# ---------- R0d (live only): draft entries that are the missing bank lines -> post the draft
if 'move_id' in O.columns and os.path.exists('live_meta.pkl'):
    _m = pickle.load(open('live_meta.pkl', 'rb')); _more = pickle.load(open('live_more.pkl', 'rb')) if os.path.exists('live_more.pkl') else {}
    _dref = {m['id']: m for m in _more.get('drafts_mv', [])}
    for (acc, mid), g in _m['drafts'].groupby(['Account', 'move_id']):
        pool = s_open(acc); pool = pool[(pool.Date - g.date.min()).abs().dt.days <= 20]
        got, taken = [], set()
        for b in g.balance:
            c = pool[((pool.amt - b).abs() <= 0.01) & ~pool.sid.isin(taken)]
            if not len(c): break
            s = c.assign(dd=(c.Date - g.date.min()).abs().dt.days).sort_values('dd').iloc[0]; got.append(s.sid); taken.add(s.sid)
        if len(got) != len(g):
            ids = subset(list(zip(pool.sid, pool.amt)), round(g.balance.sum(), 2), maxn=22)
            got = ids if ids else ([pool[(pool.amt - g.balance.sum()).abs() <= 0.01].sid.iloc[0]] if len(pool[(pool.amt - g.balance.sum()).abs() <= 0.01]) else [])
        if got:
            info = _dref.get(mid, {}); ref = info.get('ref', ''); who = (info.get('create_uid') or [0, '?'])[1]
            add('RECORD', 'PROVEN', [], got, round(S.loc[got, 'amt'].sum(), 2),
                reason=f"The bank lines are already prepared in PGRE as DRAFT entry id {mid} ('{ref}', created by {who}) but it was never posted.",
                evidence=f"draft lines {', '.join(f'{b:,.2f}' for b in g.balance)} = " + ', '.join(f"row {int(S.loc[i, 'row'])} {S.loc[i, 'amt']:,.2f}" for i in got),
                entry=f"Post the existing draft entry (id {mid}, '{ref}'). Do not create a new entry.", rule='R0d post draft', acct=acc)

# ---------- R1: lump voucher matched to the bank + unit-level receipts for the same money (double booking)
for acc in O.Account.unique():
    oo = o_open(acc)
    for keys in (['Date', 'Partner'], ['Date']):
        for _, g in oo[~oo.oid.isin(used_o)].groupby(keys, dropna=False):
            g = g[~g.oid.isin(used_o)]
            if len(g) < 2: continue
            tot = round(g.amt.sum(), 2)
            for _, srw in S[(S.Account == acc) & ~S.open & ~S.legacy & (S.Date - g.Date.iloc[0]).abs().dt.days.le(5)
                            & ((S.amt - tot).abs() <= 1.0)].iterrows():
                lumps = [m for m in srw.matched_to if m not in set(g.move)]
                lump_lines = O[(O.Account == acc) & O.move.isin(lumps) & ~O.oid.isin(used_o)]
                if len(lumps) == 1 and len(lump_lines) == 1 and abs(lump_lines.amt.iloc[0] - srw.amt) <= 0.01 \
                        and str(lump_lines.move.iloc[0]).startswith(('MISC', 'BR/', 'CR/')):
                    L = lump_lines.iloc[0]; diff = round(tot - L.amt, 2)
                    add('REVERSE', 'PROVEN', [L.oid], [], -L.amt,
                        reason=f"Double booking: the bank credit was booked once as lump voucher {L.move} and again as "
                               f"{len(g)} detail entries ({', '.join(g.move)}) that sum to {tot:,.2f}.",
                        evidence=f"{srow(srw.sid)} is the only bank movement; lump {orow(L.oid)}; detail total {tot:,.2f} "
                                 f"(diff {diff:,.2f}).",
                        entry=f"Reverse {L.move} (Reverse Entry, all lines). Then reconcile statement row {int(srw['row'])} "
                              f"to the {len(g)} receipts. Keep the detail entries: they carry the unit/invoice allocation.",
                        rule='R1 lump+detail')
                    for oid in g.oid:
                        add('KEEP', 'PROVEN', [oid], [], 0, reason=f"Unit-level receipt for the bank credit on statement row "
                            f"{int(srw['row'])}; stays once lump {L.move} is reversed.",
                            evidence=srow(srw.sid), entry='No entry. Reconcile to the statement line.', rule='R1 detail kept')
                    if abs(diff) >= 0.01:
                        add('AMEND', 'PROVEN', [], [], -diff, reason=f"Rounding between the {len(g)} receipts and the bank credit.",
                            evidence=f"receipts {tot:,.2f} vs bank {srw.amt:,.2f}",
                            entry=f"Write-off {abs(diff):,.2f} to the rounding/exchange difference account when reconciling "
                                  f"statement row {int(srw['row'])}.", rule='R1 rounding', acct=acc)
                    break


# ---------- R0a: "Reversal of: X" - Odoo already reversed X; the pair nets to nil on the bank account
for r in o_open()[o_open().label.str.contains(r'Reversal of:', case=False)].itertuples():
    src = re.search(r'Reversal of:\s*(\S+)', r.label)
    if not src or r.oid in used_o: continue
    pair = O[(O.move == src.group(1)) & (O.Account == r.Account) & ((O.amt + r.amt).abs() <= 0.01) & ~O.oid.isin(used_o)]
    if len(pair):
        p = pair.iloc[0]
        for oid, other in ((r.oid, p.move), (p.oid, r.move)):
            add('KEEP', 'PROVEN', [oid], [], 0,
                reason=f"Already reversed in Odoo: {p.move} and its reversal {r.move} cancel each other; no bank movement either way.",
                evidence=f"{orow(p.oid)} + {orow(r.oid)} = 0.00", entry='No entry. Reconcile the pair against each other (net nil).',
                rule='R0a reversed pair')

# ---------- windows used by the period-voucher rules
def windows(acc, v):
    ms = v.Date.to_period('M').start_time; me = v.Date.to_period('M').end_time.normalize()
    prev = O[(O.Account == acc) & (O.g == v.g) & (O.Date < v.Date) & (O.Date >= ms) & (O.move.str.startswith('MISC'))]
    w = [(ms, me), (ms, v.Date), (v.Date, me)]
    if len(prev): w.append((prev.Date.max() + pd.Timedelta(days=1), v.Date))
    pm = (v.Date.to_period('M') - 1); w.append((pm.start_time, pm.end_time.normalize()))
    return w

# ---------- R2: period voucher equals the period's UNMATCHED statement lines -> supported, keep & reconcile
# ---------- R3: period voucher equals statement lines ALREADY booked line-by-line -> overlay duplicate, reverse
def period_rules(only_supported):
  for v in O[O.open & O.move.str.startswith(('MISC', 'BP/', 'BR/', 'CP/', 'CR/'))].sort_values('amt', key=abs, ascending=False).itertuples():
    if v.oid in used_o: continue
    if only_supported and re.search('reversal', v.label, re.I): continue
    acc = v.Account; sgn = 1 if v.amt > 0 else -1
    base = S[(S.Account == acc) & ~S.legacy & (S.amt * sgn > 0)]
    done = False
    for (a, b) in windows(acc, v):
        win = base[(base.Date >= a) & (base.Date <= b)]
        for gsel in ([v.g] if v.g != 'OTH' else []) + [None]:
            ww = win if gsel is None else win[win.g == gsel]
            un = ww[ww.open & ~ww.sid.isin(used_s)]; mt = ww[~ww.open]
            tol = 1.0
            if len(un) and abs(un.amt.sum() - v.amt) <= tol:
                diff = round(v.amt - un.amt.sum(), 2)
                add('KEEP', 'PROVEN' if abs(diff) <= 0.05 else 'PROBABLE', [v.oid], list(un.sid), -diff,
                    reason=f"Period summary voucher is supported by the bank: it equals the {len(un)} statement lines of "
                           f"{a:%d-%b}..{b:%d-%b-%Y} that are not otherwise in Odoo.",
                    evidence=f"voucher {v.amt:,.2f} = sum of statement rows {', '.join(str(int(x)) for x in un['row'][:25])}"
                             f"{' ...' if len(un) > 25 else ''} ({un.amt.sum():,.2f})",
                    entry='No new entry. Reconcile the voucher to these statement lines.' +
                          (f" Correct {diff:,.2f} rounding." if abs(diff) >= 0.01 else ''), rule='R2 period supported')
                done = True; break
            if only_supported: continue
            if len(mt) and abs(mt.amt.sum() - v.amt) <= tol:
                add('REVERSE', 'PROVEN' if abs(mt.amt.sum() - v.amt) <= 0.05 else 'PROBABLE', [v.oid], [], -v.amt,
                    reason=f"Overlay duplicate: the voucher repeats {len(mt)} bank lines of {a:%d-%b}..{b:%d-%b-%Y} that are "
                           f"already booked line by line in the bank journal.",
                    evidence=f"voucher {v.amt:,.2f} = matched statement total {mt.amt.sum():,.2f}; e.g. "
                             + '; '.join(f"row {int(r['row'])}->{','.join(r.matched_to[:1])}" for _, r in mt.head(4).iterrows()),
                    entry=f"Reverse {v.move} (Reverse Entry, all lines). The bank-journal lines already carry these receipts.",
                    rule='R3 period overlay')
                done = True; break
            if only_supported: continue
            if len(mt) and len(un) and abs(ww[~ww.sid.isin(used_s) | ~ww.open].amt.sum() - v.amt) <= tol:
                add('REVERSE', 'PROBABLE', [v.oid], [], -v.amt,
                    reason=f"Overlay duplicate: the voucher equals the whole period total; {len(mt)} of those bank lines are "
                           f"already booked line by line, the other {len(un)} are recorded separately below.",
                    evidence=f"voucher {v.amt:,.2f} = matched {mt.amt.sum():,.2f} + unrecorded {un.amt.sum():,.2f}",
                    entry=f"Reverse {v.move}; record the {len(un)} unrecorded statement lines individually (see RECORD rows).",
                    rule='R3 period overlay (mixed)')
                done = True; break
        if done: break


period_rules(True)

# ---------- R0b: bulk "Reversal of Multiple units JVs" - Finance already cancelled the year's lump collection vouchers;
#            the only error left is the gap between what the reversal took out and what the lumps put in.
for acc in O.Account.unique():
    revs = o_open(acc); revs = revs[revs.label.str.contains('Reversal of Multiple', case=False)].sort_values('Date')
    prev = pd.Timestamp('2000-01-01')
    for day, rr in revs.groupby('Date'):
        lumps = o_open(acc); lumps = lumps[(lumps.Date <= day) & (lumps.Date > prev) & (lumps.g == 'COLL')
                                           & (lumps.amt * rr.amt.sum() < 0) & lumps.move.str.startswith('MISC')]
        prev = day
        net = round(lumps.amt.sum() + rr.amt.sum(), 2)
        rmoves = ', '.join(rr.move)
        for oid in lumps.oid:
            add('KEEP', 'PROVEN', [oid], [], 0,
                reason=f"Lump collection voucher already cancelled by the bulk reversal {rmoves} ({day:%d-%b-%Y}). "
                       f"The unit receipts in the bank journal carry this money.",
                evidence=f"{orow(oid)}; lumps in the period {lumps.amt.sum():,.2f} vs reversal {rr.amt.sum():,.2f}",
                entry=f'No separate entry. Covered by the correcting entry on {rr.move.iloc[0]}.', rule='R0b lump covered by bulk reversal')
        conf = 'PROVEN' if abs(net) <= 50 else 'NEEDS DOCUMENT'
        for i, r in enumerate(rr.itertuples()):
            eff = -net if i == 0 else 0
            add('AMEND' if abs(net) >= 0.01 else 'KEEP', conf, [r.oid], [], eff,
                reason=(f"Bulk reversal of the lump collection vouchers. The {len(lumps)} lumps it was meant to cancel total "
                        f"{lumps.amt.sum():,.2f}; the reversal(s) total {rr.amt.sum():,.2f}. Net left on the bank account: {net:,.2f}"
                        + (" - the reversal took out MORE than the lumps put in (account understated)." if net < 0 else
                           " - part of the lumps is still on the bank account (overstated)." if net > 0 else ".")),
                evidence=f"reversal {rmoves}; lumps {', '.join(lumps.move)}",
                entry=(f"Post ONE correcting entry of {abs(net):,.2f} on {acc.split(' - ')[0]}: "
                       f"{'Dr bank / Cr' if net < 0 else 'Cr bank / Dr'} the contra account used by {r.move} (customer advances/receivable), "
                       f"ref '{r.move} correction'. Do not reverse the reversal itself."
                       if i == 0 and abs(net) >= 0.01 else 'No entry (part of the same reversal group).'),
                rule='R0b bulk reversal residual')

period_rules(False)

# ---------- R4: same voucher re-posted in another period (wrong-year copies) before the statement exists
for v in O[O.open].itertuples():
    if v.oid in used_o: continue
    twins = O[(O.Account == v.Account) & (O.oid != v.oid) & ((O.amt - v.amt).abs() <= 1.0) & (O.g == v.g)
              & ((O.Date - v.Date).abs().dt.days > 20)]
    if len(twins) and v.Date < stmt_start[v.Account]:
        t = twins.iloc[0]
        add('REVERSE', 'PROVEN' if v.g != 'OTH' and v.label[:12].lower() == str(t.label)[:12].lower() or v.g in ('COLL', 'RET') else 'PROBABLE', [v.oid], [], -v.amt,
            reason=f"Copy of {t.move} ({t.Date:%d-%b-%Y}) posted in a period before this bank account's statement starts "
                   f"({stmt_start[v.Account]:%d-%b-%Y}); the money cannot have moved through this account then.",
            evidence=f"{orow(v.oid)} vs twin {orow(t.oid)} (diff {v.amt - t.amt:,.2f})",
            entry=f"Reverse {v.move} (Reverse Entry, all lines).", rule='R4 wrong-period copy')

# ---------- R5: possible duplicates - excess postings over the bank's count of the same amount/date
for (acc, amt), g in O[O.open & O['ms'].eq('POSSIBLE DUPLICATE (ODOO)') & ~O.oid.isin(used_o)].groupby(['Account', 'amt']):
    for v in g.sort_values('move', ascending=False).itertuples():
        if v.oid in used_o: continue
        near = lambda df: df[(df.Account == acc) & ((df.amt - amt).abs() <= 0.01) & ((df.Date - v.Date).abs().dt.days <= 3)]
        o_all = near(O); s_all = near(S[~S.legacy])
        kept = o_all[~o_all.open | o_all.oid.isin(used_o) & ~o_all.oid.isin([v.oid])]
        if len(o_all) > len(s_all) and len(o_all) >= 2:
            twin = kept.iloc[0] if len(kept) else o_all[o_all.oid != v.oid].iloc[0]
            add('REVERSE', 'PROVEN' if len(kept) else ('NEEDS DOCUMENT' if v.Date < stmt_start[acc] else 'PROBABLE'), [v.oid], [], -v.amt,
                reason=f"Duplicate posting: Odoo holds {len(o_all)} postings of {amt:,.2f} around {v.Date:%d-%b-%Y}, the bank "
                       f"shows {len(s_all)}. {twin.move} is the original" + (" (already matched to the bank)." if len(kept) else "."),
                evidence=f"{orow(v.oid)}; original {orow(twin.oid)}" + (f"; {srow(s_all.sid.iloc[0])}" if len(s_all) else ''),
                entry=f"Reverse {v.move} (Reverse Entry). If it is a receipt, unreconcile it from the invoice first so the "
                      f"invoice stays paid by {twin.move}.", rule='R5 duplicate')

# ---------- R6: same amount, open on both sides, same account, date shift <= 120 days
for v in o_open().sort_values('amt', key=abs, ascending=False).itertuples():
    if v.oid in used_o: continue
    c = s_open(v.Account); c = c[((c.amt - v.amt).abs() <= 0.01)]
    if not len(c): continue
    c = c.assign(dd=(c.Date - v.Date).abs().dt.days).sort_values('dd')
    if c.dd.iloc[0] <= 120:
        s = c.iloc[0]
        add('AMEND' if s.dd > 5 else 'KEEP', 'PROVEN' if s.dd <= 45 else 'PROBABLE', [v.oid], [s.sid], 0,
            reason=f"Same amount on the bank {int(s.dd)} days apart" + (" - posted in the wrong date/period." if s.dd > 5 else "."),
            evidence=f"{orow(v.oid)} <-> {srow(s.sid)}",
            entry=(f"Change the accounting date of {v.move} to {s.Date:%d-%b-%Y} (reset to draft, edit date, repost) and reconcile."
                   if s.dd > 5 else "No entry. Reconcile."), rule='R6 date shift')

# ---------- R7: amount differences flagged by the bank rec against a named Odoo entry
for s in s_open()[s_open()['ms'].eq('POSSIBLE AMOUNT DIFF')].itertuples():
    m = re.search(r'vs Odoo (\S+)', str(d['ub'].set_index(['Account', 'Sheet row']).loc[(s.Account, s.row), 'Reason'])
                  if (s.Account, s.row) in d['ub'].set_index(['Account', 'Sheet row']).index else '')
    if not m: continue
    cand = o_open(s.Account); cand = cand[cand.move == m.group(1)]
    if len(cand) != 1: continue
    v = cand.iloc[0]; diff = round(s.amt - v.amt, 2)
    add('AMEND', 'PROVEN' if abs(diff) <= max(50, abs(s.amt) * 0.1) else 'PROBABLE', [v.oid], [s.sid], diff,
        reason=f"Posted at {v.amt:,.2f}; the bank shows {s.amt:,.2f} (difference {diff:,.2f}).",
        evidence=f"{orow(v.oid)} <-> {srow(s.sid)}",
        entry=f"Amend {v.move} to {s.amt:,.2f} (reset to draft, correct the bank and contra lines by {diff:,.2f}, repost), "
              f"or post the {diff:,.2f} difference to its contra (e.g. bank charges/VAT) and reconcile.", rule='R7 amount diff')


# ---------- R8b (live only): bundle voucher - every contra line of the voucher is its own bank line on the statement
import os
META = pickle.load(open('live_meta.pkl', 'rb')) if 'move_id' in O.columns and os.path.exists('live_meta.pkl') else None
if META:
    bank_ids = set(META['G'])
    for v in o_open().sort_values('amt', key=abs, ascending=False).itertuples():
        if v.oid in used_o: continue
        legs = [b for a, n, b in META['cnum'].get(v.move_id, []) if a not in bank_ids]
        if len(legs) < 2 or abs(sum(legs) + v.amt) > 1.0: continue
        pool = s_open(v.Account); pool = pool[(pool.Date - v.Date).abs().dt.days <= 45]
        got, taken = [], set()
        for b in sorted(legs, key=abs, reverse=True):
            c = pool[((pool.amt + b).abs() <= 0.01) & ~pool.sid.isin(taken)]
            if not len(c): break
            s = c.assign(dd=(c.Date - v.Date).abs().dt.days).sort_values('dd').iloc[0]; got.append(s.sid); taken.add(s.sid)
        if len(got) == len(legs):
            add('KEEP', 'PROVEN', [v.oid], got, 0,
                reason=f"Bundle voucher: its {len(legs)} contra lines are {len(legs)} separate bank lines on the statement.",
                evidence=f"{orow(v.oid)} = " + ' + '.join(f"row {int(S.loc[i, 'row'])} {S.loc[i, 'amt']:,.2f}" for i in got[:12]),
                entry='No entry. Reconcile the voucher to these statement lines.', rule='R8b bundle voucher')

# ---------- R8c: group of postings (same partner or same day, +/-7d) equals one bank line within rounding
for s in s_open().sort_values('amt', key=abs, ascending=False).itertuples():
    if s.sid in used_s: continue
    c = o_open(s.Account); c = c[(c.amt * s.amt > 0) & ((c.Date - s.Date).abs().dt.days <= 7)]
    for key in ('Partner', 'Date'):
        hit = None
        for _, g in c.groupby(key):
            if len(g) >= 2 and abs(g.amt.sum() - s.amt) <= 1.0: hit = g; break
        if hit is not None:
            diff = round(s.amt - hit.amt.sum(), 2)
            add('KEEP' if abs(diff) < 0.01 else 'AMEND', 'PROVEN', list(hit.oid), [s.sid], diff,
                reason=f"{len(hit)} postings (same {key.lower()}) together are one bank line" + (f"; {diff:,.2f} rounding." if abs(diff) >= 0.01 else '.'),
                evidence=f"{srow(s.sid)} = {', '.join(hit.move[:8])}{' ...' if len(hit) > 8 else ''} ({hit.amt.sum():,.2f})",
                entry='No entry. Reconcile the postings to the statement line.' + (f" Write off {abs(diff):,.2f} rounding." if abs(diff) >= 0.01 else ''),
                rule='R8c group to one line')
            break

# ---------- R8: one Odoo line = several open statement lines (same account, +/-7 days) and the reverse
for v in o_open().sort_values('amt', key=abs, ascending=False).itertuples():
    if v.oid in used_o: continue
    c = s_open(v.Account); c = c[(c.amt * v.amt > 0) & ((c.Date - v.Date).abs().dt.days <= 7)]
    c = c.assign(dd=(c.Date - v.Date).abs().dt.days).sort_values('dd')
    ids = subset(list(zip(c.sid, c.amt)), v.amt)
    if ids:
        add('KEEP', 'PROVEN' if len(ids) <= 6 else 'PROBABLE', [v.oid], ids, 0,
            reason=f"One Odoo posting covers {len(ids)} bank lines (e.g. charge + VAT, split transfer).",
            evidence=f"{orow(v.oid)} = " + ' + '.join(f"row {int(S.loc[i, 'row'])} {S.loc[i, 'amt']:,.2f}" for i in ids[:10]),
            entry='No entry. Reconcile the posting to these statement lines.', rule='R8 one-to-many')
for s in s_open().sort_values('amt', key=abs, ascending=False).itertuples():
    if s.sid in used_s: continue
    c = o_open(s.Account); c = c[(c.amt * s.amt > 0) & ((c.Date - s.Date).abs().dt.days <= 7)]
    c = c.assign(dd=(c.Date - s.Date).abs().dt.days).sort_values('dd')
    ids = subset(list(zip(c.oid, c.amt)), s.amt)
    if ids:
        add('KEEP', 'PROVEN' if len(ids) <= 6 else 'PROBABLE', ids, [s.sid], 0,
            reason=f"{len(ids)} Odoo postings together equal one bank line.",
            evidence=f"{srow(s.sid)} = " + ' + '.join(orow(i) for i in ids[:8]),
            entry='No entry. Reconcile the postings to the statement line.', rule='R8 many-to-one')

# ---------- R9: posted to the wrong bank/cash account (amount sits open on another account's statement)
for v in o_open().sort_values('amt', key=abs, ascending=False).itertuples():
    if v.oid in used_o: continue
    c = s_open(); c = c[(c.Account != v.Account) & ((c.amt - v.amt).abs() <= 0.01) & ((c.Date - v.Date).abs().dt.days <= 7)]
    if len(c):
        s = c.assign(dd=(c.Date - v.Date).abs().dt.days).sort_values('dd').iloc[0]
        add('RECLASS', 'PROVEN' if s.dd <= 2 else 'PROBABLE', [v.oid], [s.sid], -v.amt,
            reason=f"Posted to {v.Account.split(' - ')[0]} but the money moved through {s.Account.split(' - ')[0]}.",
            evidence=f"{orow(v.oid)}; no bank line in its own account; {s.Account.split(' - ')[0]} {srow(s.sid)}",
            entry=f"Amend {v.move}: replace the {v.Account.split(' - ')[0]} bank line with {s.Account.split(' - ')[0]} "
                  f"(same amount and contra), or reverse it and re-post in the right journal. Then reconcile.",
            rule='R9 wrong account')
        acts[-1]['effect_other'] = (s.Account, v.amt)

# ---------- R10: remaining Odoo-only lines -> reverse (no bank movement exists in any account)
for v in o_open().itertuples():
    tw = O[(O.Account == v.Account) & (O.oid != v.oid) & ~O.open & ((O.amt - v.amt).abs() <= 0.01) & ((O.Date - v.Date).abs().dt.days <= 3)]
    if len(tw) and len(S[(S.Account == v.Account) & ((S.amt - v.amt).abs() <= 0.01) & ((S.Date - v.Date).abs().dt.days <= 3)]) <= len(tw):
        t = tw.iloc[0]
        add('REVERSE', 'PROVEN', [v.oid], [], -v.amt,
            reason=f"Duplicate posting: {t.move} already carries this bank movement (matched to the statement); this second posting has none.",
            evidence=f"{orow(v.oid)}; original {orow(t.oid)}",
            entry=f"Reverse {v.move} (Reverse Entry). If it is a receipt/PDC payment, unreconcile it first so the document stays settled by {t.move}.",
            rule='R5 duplicate')
        continue
    before = v.Date < stmt_start[v.Account]
    big = abs(v.amt) >= 50000
    cash = v.Account.startswith('Cash')
    conf = 'NEEDS DOCUMENT' if (before or cash or big) else 'PROBABLE'
    plug = re.search(r'adjusting entry for balance|round ?off|reconciliation difference|cash book adjustment', v.label, re.I)
    if plug: conf = 'PROBABLE'
    why = ("balancing plug entry - it forced the ledger to a figure instead of recording a bank movement; once the listed "
           "corrections are posted it is no longer needed" if plug else "dated before this account's statement starts - get the earlier statement first" if before else
           "the cash book is a spreadsheet, not a bank record - confirm with the cash custodian" if cash else
           "material amount - check the source document before reversing" if big else
           "no statement line in any account within the period, and no combination of lines matches")
    add('REVERSE', conf, [v.oid], [], -v.amt,
        reason=f"Bank-side entry with no movement on the bank statement ({v.ms}). {why}.",
        evidence=f"{orow(v.oid)}; searched: same amount any date +/-120d in own account, +/-7d in all 14 accounts, "
                 f"sums of 2..22 lines +/-7d - no match.",
        entry=f"Reverse {v.move} (Reverse Entry, all lines). If the money is shown to have arrived elsewhere, reclass instead.",
        rule='R10 unsupported')

# ---------- R11: internal transfers missing on both statements -> one entry each
for s in s_open().sort_values('amt', key=abs, ascending=False).itertuples():
    if s.sid in used_s or s.amt >= 0: continue
    c = s_open(); c = c[(c.Account != s.Account) & ((c.amt + s.amt).abs() <= 0.01) & ((c.Date - s.Date).abs().dt.days <= 5)]
    if len(c):
        t = c.assign(dd=(c.Date - s.Date).abs().dt.days).sort_values('dd').iloc[0]
        a1, a2 = s.Account.split(' - ')[0], t.Account.split(' - ')[0]
        add('RECORD', 'PROVEN', [], [s.sid, t.sid], s.amt + t.amt,
            reason=f"Transfer between own accounts {a1} -> {a2}, on both statements, in neither Odoo journal.",
            evidence=f"{a1} {srow(s.sid)}; {a2} {srow(t.sid)}",
            entry=f"Internal transfer {abs(s.amt):,.2f}: Dr {a2} / Cr {a1} (via the internal-transfer / IC account if the "
                  f"two accounts belong to different companies). Date {s.Date:%d-%b-%Y}.", rule='R11 internal transfer')

# ---------- R12: remaining statement lines -> record
CONTRA = {'COLL': 'Customer receipt: register a Payment on the unit invoice (Receive Money), not a journal voucher',
          'RET': 'Retention transfer: Dr Retention account / Cr Escrow account',
          'CHG': 'Bank charges (VAT on charges to input VAT where invoiced)'}
for s in s_open().itertuples():
    big = abs(s.amt) >= 50000
    contra = CONTRA.get(s.g, f"Contra per GL group '{s.glg}' / counterparty '{s.Counterparty}'")
    add('RECORD', 'NEEDS DOCUMENT' if big or s.ms == 'NO DATE' else 'PROVEN', [], [s.sid], s.amt,
        reason=f"On the bank statement, not in Odoo ({s.ms}).",
        evidence=f"{srow(s.sid)}; counterparty {s.Counterparty}; remarks {str(s.Remarks)[:60]}",
        entry=f"{'Dr' if s.amt > 0 else 'Cr'} bank {abs(s.amt):,.2f} / {'Cr' if s.amt > 0 else 'Dr'} {contra}.",
        rule='R12 record')

# sanity: every open line handled exactly once
assert set(O[O.open].oid) <= used_o, 'open Odoo lines left'
assert set(S[S.open].sid) <= used_s, 'open statement lines left'
pickle.dump(dict(acts=acts, S=S, O=O), open('acts.pkl', 'wb'))
df = pd.DataFrame(acts)
print(df.groupby(['rule', 'kind', 'conf']).agg(n=('effect', 'size'), effect=('effect', 'sum')).round(2).to_string())
