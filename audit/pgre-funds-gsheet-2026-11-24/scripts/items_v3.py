"""Rebuild ITEMS (PGRE FUNDS) from the live PG Funds file and PGRE, with formulas that stay correct as PGRE moves.

Model, per PG Funds sheet ("group" of PGRE accounts; the first account is the one PG FUNDS vs PGRE reports on):
  PG Funds balance (treasury's own running balance) = PGRE live + open ITEMS, to the cent.
  * Opening difference at the cut-off  = typed PG Funds balance at 31-Oct (col N) - live LEDGER of the group up to 31-Oct.
  * Retention, per month after 31-Oct  = typed PG Funds retention for the month (col N) - live LEDGER retention that month;
    the escrow side mirrors it (= minus the retention row). PGRE books retention as one month-end transfer, the bank daily.
  * Lines after 31-Oct paired 1:1 (same amount, +/-7 days, nearest date), then 2:1 both ways (charge + VAT, split receipt).
    Unpaired PG Funds line -> clears when a LEDGER line of the group, same amount, +/-7 days, changed after the baseline, exists
    (one line clears one item). Unpaired PGRE line -> 'Cleared in PGRE' when LEDGER shows it Not posted, 'Not synced yet'
    (counted 0, LEDGER does not hold it) when the sync has not delivered it.
Read-only on PGRE (ro.call). usage: python items_v3.py <PGD-Funds.xlsx> <out.json>
"""
import json, sys, warnings
from collections import defaultdict
from datetime import datetime, timezone, timedelta
warnings.filterwarnings('ignore')
import pgf_checks as P
from ro import call

CUT, TODAY = datetime(2026, 10, 31), datetime(2026, 12, 1)
# PG Funds sheet -> PGRE accounts (first = reporting row). Cash Account: the group cash box; PGRE books its receipts and
# deposits on the companies' own "Cash" accounts too (885, 1221, 381, 213, 1053), which have no PG Funds sheet of their own.
GROUPS = {'PBR1-UBL': [4641], 'PBR1-FAB': [4642], 'PBR1-Escrow-RAK': [4650], 'PBR2-MSHQ': [4259], 'PBR2-Escrow-MSHQ': [4260],
          'IC3-UBL-PBR1': [2645], 'PRY-UBL (IC3)': [6510], 'PRY-UBL (IC3) Escrow': [6513], 'PH-MSHQ': [1330], 'PH-UBL': [6504],
          'PGI_MSHQ_PGS': [2375, 5050], 'PGI_MSHQ_USD': [2165], 'Merchant Account': [4638],
          'Cash Account': [717, 5051, 885, 1221, 381, 213, 1053], 'Noqoodi': [6515], 'AlaanCard': [5056, 1324, 2241, 2647],
          'Cash AJ': [5052, 4639], 'Cash-Deca-PBR1': [6531], 'Cash-Deca-PBR2': [4273], 'CASH_PGS_HO': [2206], 'CASH_PGS_GT': [6485]}
RET = {'PBR1-Escrow-RAK': ('PBR1-Escrow-RAK Retention', 4651), 'PBR2-Escrow-MSHQ': ('PBR2-Escrow-MSHQ Retention', 4261),
       'PRY-UBL (IC3) Escrow': ('PRY-UBL (IC3) Retention', 6753)}
is_ret = lambda x: 'reten' in x['gl'].lower()
D = lambda d: f'=DATE({d.year},{d.month},{d.day})'


def subset(pool, key, target, maxk=4):
    """Smallest set of 2..maxk lines from pool whose amounts add up to target (to the cent), or None."""
    from itertools import combinations
    pool = sorted(pool, key=lambda p: -abs(p[key]))[:14]          # ponytail: 14 largest candidates bound the search
    for k in range(2, maxk + 1):
        for c in combinations(pool, k):
            if abs(sum(p[key] for p in c) - target) < 0.005:
                return c
    return None


def main():
    lines = [x for x in P.parse(sys.argv[1]) if x['sheet'] in GROUPS]
    base = datetime.now(timezone.utc).replace(microsecond=0)
    accs = sorted({a for v in GROUPS.values() for a in v} | {a for _, a in RET.values()})
    ctx = {'allowed_company_ids': [1, 2, 3, 4, 5, 6, 7]}
    L = call('account.move.line', 'search_read', [('account_id', 'in', accs), ('parent_state', '=', 'posted'), ('date', '>', '2026-10-31')],
             ['id', 'move_id', 'date', 'account_id', 'balance', 'name', 'ref', 'partner_id'], context=ctx)
    now = {g['account_id'][0]: g['balance'] for g in call('account.move.line', 'read_group', [('account_id', 'in', accs), ('parent_state', '=', 'posted')],
                                                           ['balance:sum'], ['account_id'], context=ctx, lazy=False)}
    for y in L:
        y['d'] = datetime.strptime(y['date'], '%Y-%m-%d'); y['amt'] = round(y['balance'], 2); y['acc'] = y['account_id'][0]
    # escrow line that mirrors a retention line (same move, opposite amount); other lines of that move (e.g. the bank
    # charge PGRE puts on the month-end transfer) pair like any line
    racc_set = {a for _, a in RET.values()}
    ret_amt = defaultdict(float)
    for y in L:
        if y['acc'] in racc_set:
            ret_amt[y['move_id'][0]] += y['amt']
    mirror_ids = set()
    for y in L:
        mv = y['move_id'][0]
        if mv in ret_amt and y['acc'] not in racc_set and mv not in {m for m, _ in mirror_ids} and abs(y['amt'] + ret_amt[mv]) < 0.005:
            mirror_ids.add((mv, y['id']))
    mirror_ids = {i for _, i in mirror_ids}
    gof = {a: g for g, v in GROUPS.items() for a in v}

    # last running balance per sheet (treasury's own figure); undated lines stay inside it
    bal = {}
    for x in lines:
        if x['balance'] is not None:
            bal[x['sheet']] = x['balance']
    rows, checks = [], {}

    def item(sheet, acc, typ, date, amount, ref, detail, line_id='', typed=None):
        rows.append(dict(sheet=sheet, acc=acc, typ=typ, date=date, amount=round(amount, 2), ref=ref, detail=detail[:60], line_id=line_id, typed=typed))

    for sheet, gaccs in GROUPS.items():
        own = [x for x in lines if x['sheet'] == sheet]
        post = [x for x in own if x['date'] and x['date'] > CUT]
        B = round(bal.get(sheet, sum(x['net'] for x in own)), 2)
        at_cut = round(B - sum(x['net'] for x in post), 2)
        pg_cut = sum(v for a in gaccs for v in [now.get(a, 0) - sum(y['amt'] for y in L if y['acc'] == a)])
        item(sheet, gaccs[0], 'Opening difference at 31-Oct', CUT, at_cut - pg_cut, 'PG Funds balance at 31-Oct (col N)',
             'PG Funds at 31-Oct - PGRE at 31-Oct (live)', typed=at_cut)
        # PGRE lines of the group after the cut-off, minus internal moves (lines of one move within the group netting to 0)
        g = [y for y in L if y['acc'] in gaccs and y['id'] not in mirror_ids]
        by_move = defaultdict(list)
        for y in g:
            by_move[y['move_id'][0]].append(y)
        g = [y for m in by_move.values() if not (len(m) > 1 and abs(sum(z['amt'] for z in m)) < 0.005) for y in m]
        s = [x for x in post if not (sheet in RET and is_ret(x))]
        used_s, used_g = set(), set()
        for x in sorted(s, key=lambda x: x['date']):                                   # 1:1, nearest date
            c = [y for y in g if y['id'] not in used_g and abs(y['amt'] - x['net']) < 0.005 and abs((y['d'] - x['date']).days) <= 7]
            if c:
                m = min(c, key=lambda y: (abs((y['d'] - x['date']).days), y['id']))
                used_g.add(m['id']); used_s.add(id(x))
        for x in s:                                                                    # one PG Funds line = 2-4 PGRE lines
            if id(x) not in used_s:
                hit = subset([y for y in g if y['id'] not in used_g and abs((y['d'] - x['date']).days) <= 3], 'amt', x['net'])
                if hit:
                    used_g.update(h['id'] for h in hit); used_s.add(id(x))
        for y in g:                                                                    # one PGRE line = 2-4 PG Funds lines
            if y['id'] not in used_g:
                hit = subset([x for x in s if id(x) not in used_s and abs((y['d'] - x['date']).days) <= 3], 'net', y['amt'])
                if hit:
                    used_s.update(id(h) for h in hit); used_g.add(y['id'])
        for x in s:                                   # PG Funds lines that cancel among themselves (cheque return, card fee split)
            if id(x) not in used_s:            # same description only: a deposit and a transfer out are real lines PGRE lacks
                same = [z for z in s if z is not x and id(z) not in used_s and abs((z['date'] - x['date']).days) <= 3
                        and z['desc'][:24].lower() == x['desc'][:24].lower()]
                hit = next(([z] for z in same if abs(z['net'] + x['net']) < 0.005), None) or subset(same, 'net', -x['net'], 3)
                if hit:
                    used_s.update([id(x)] + [id(z) for z in hit])
        for x in s:
            if id(x) not in used_s:
                item(sheet, gaccs[0], 'In PG Funds, not in PGRE', x['date'], x['net'], f"{sheet} row {x['row']}",
                     ' / '.join(v for v in (x['desc'], x['party']) if v))
        for y in g:
            if y['id'] not in used_g:
                item(sheet, gaccs[0], 'In PGRE, not in PG Funds', y['d'], -y['amt'], y['move_id'][1],
                     ' / '.join(str(v) for v in (y['name'], y['ref'], y['partner_id'] and y['partner_id'][1]) if v), line_id=y['id'])
        checks[sheet] = (B, gaccs)
        if sheet in RET:                                                               # retention: month totals
            rsheet, racc = RET[sheet]
            rl = [x for x in own if is_ret(x)]
            rB = round(-sum(x['net'] for x in rl), 2)
            r_cut = round(-sum(x['net'] for x in rl if not x['date'] or x['date'] <= CUT), 2)
            pg_rcut = now.get(racc, 0) - sum(y['amt'] for y in L if y['acc'] == racc)
            item(rsheet, racc, 'Opening difference at 31-Oct', CUT, r_cut - pg_rcut, 'PG Funds retention at 31-Oct (col N)',
                 'PG Funds at 31-Oct - PGRE at 31-Oct (live)', typed=r_cut)
            m = datetime(CUT.year, CUT.month, 1)
            while True:
                m = (m + timedelta(days=32)).replace(day=1)
                if m > TODAY:
                    break
                end = (m + timedelta(days=32)).replace(day=1) - timedelta(days=1)
                pgf = round(-sum(x['net'] for x in rl if x['date'] and m <= x['date'] <= end), 2)
                pgre = sum(y['amt'] for y in L if y['acc'] == racc and m <= y['d'] <= end)
                item(rsheet, racc, 'Retention for the month', end, pgf - pgre, f"PG Funds retention {m:%b-%Y} (col N)",
                     'PG Funds month total - PGRE month-end entry (live)', typed=pgf)
                item(sheet, gaccs[0], 'Retention for the month (escrow side)', end, -(pgf - pgre), f"{rsheet} {m:%b-%Y}",
                     'Mirror of the retention row: escrow moves the other way', typed='MIRROR')
            checks[rsheet] = (rB, [racc])

    # self-check: PGRE now + every item = PG Funds balance, per group (static values, before the sheet formulas take over)
    tot = defaultdict(float)
    for r in rows:
        tot[r['sheet']] += r['amount']
    bad = []
    for sh, (B, gaccs) in checks.items():
        rep = round(sum(now.get(a, 0) for a in gaccs) + tot[sh], 2)
        if abs(rep - B) >= 0.005:
            bad.append((sh, B, rep))
    print('items', len(rows), 'baseline', base.isoformat(), 'self-check', 'OK' if not bad else bad)
    json.dump(dict(baseline=base.strftime('%Y-%m-%d %H:%M:%S'), rows=[dict(r, date=r['date'].strftime('%Y-%m-%d')) for r in rows],
                   groups=GROUPS, balances={sh: B for sh, (B, _) in checks.items()}, accounts={sh: a for sh, (_, a) in checks.items()},
                   pgre_now={str(k): v for k, v in now.items()},
                   pgre_lines={sh: [[y['id'], y['amt'], y['acc'], y['date']] for y in L if y['acc'] in a] for sh, (_, a) in checks.items()}),
              open(sys.argv[2], 'w'), indent=0, default=str)
    from collections import Counter
    for (sh, t), n in sorted(Counter((r['sheet'], r['typ']) for r in rows).items()):
        print('%-30s %-40s %4d %15.2f' % (sh, t, n, sum(r['amount'] for r in rows if r['sheet'] == sh and r['typ'] == t)))


if __name__ == '__main__':
    main()
