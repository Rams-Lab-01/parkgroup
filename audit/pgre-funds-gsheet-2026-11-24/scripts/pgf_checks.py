"""Controls on a PG Funds workbook: flag the lines that would leave PGRE FUNDS unreconciled.

Reads every account sheet of the new PG Funds file (and the previous one, to see what changed), runs line checks, and
pairs post-cut-off bank lines with PGRE (read-only) the same way nov_items.py does (same account, same amount, +-7 days,
one to one). Writes <out_dir>/pgf_flags.csv and <out_dir>/pgf_flags.json (rows for the PGRE FUNDS 'PG FUNDS CHECKS' tab).
usage: python pgf_checks.py <new PGD-Funds.xlsx> <previous PGD-Funds.xlsx> <out_dir>
"""
import json, os, re, sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
import pandas as pd
from openpyxl import load_workbook

CUT, TODAY = datetime(2026, 10, 31), datetime(2026, 11, 25)
# sheet -> PGRE account ids it mirrors (pgd_ledger.PGF); None = internal checks only (cash books are not matched to PGRE)
SHEETS = {'PBR1-UBL': [4641], 'PBR1-FAB': [4642], 'PBR1-Escrow-RAK': [4650], 'PBR2-MSHQ': [4259], 'PBR2-Escrow-MSHQ': [4260],
          'IC3-UBL-PBR1': [2645], 'PRY-UBL (IC3)': [6510], 'PRY-UBL (IC3) Escrow': [6513], 'PH-MSHQ': [1330], 'PH-UBL': [6504],
          'PGI_MSHQ_PGS': [5050, 2375], 'PGI_MSHQ_USD': [2165], 'Merchant Account': [4638], 'Cash Account': [717, 5051],
          'Noqoodi': None, 'AlaanCard': None, 'Cash AJ': None, 'Cash-Deca-PBR1': None, 'Cash-Deca-PBR2': None,
          'CASH_PGS_HO': None, 'CASH_PGS_GT': None}
DATE = ['trx date', 'transaction date', 'accounting date', 'date']
OUT, IN = ['outflows', 'outflow', 'debit', 'payments'], ['inflows', 'inflow', 'credit', 'receipts']
TRANSFER = re.compile(r'interbank|inter bank|internal transfer|intercompany|inter company|fund transfer|funds transfer', re.I)

CHECKS = {  # code: (severity, title, what to do)
    'EDITED': ('High', 'Old line removed or changed since the previous file', 'Restore it, or record why it changed: reconciled history must not move'),
    'BALANCE': ('High', 'Running balance break', 'Balance must be previous balance + inflow - outflow; check for a typed balance or an inserted row'),
    'DUP': ('High', 'Possible duplicate', 'Same date, amount, description and party twice; keep both only if the bank statement shows both'),
    'NOT_PGRE': ('High', 'In PG Funds, not in PGRE', 'Record it in PGRE (Odoo) or correct the PG Funds line'),
    'PGRE_ONLY': ('High', 'In PGRE, not in PG Funds', 'Add the bank line to PG Funds, or reverse the PGRE entry if wrong'),
    'NODATE': ('High', 'Amount without a valid date', 'Enter the transaction date'),
    'FUTURE': ('High', 'Date in the future', 'Correct the date'),
    'LATE': ('Medium', 'Added with an old date', 'New in this file but dated before the previous file; confirm with the bank statement'),
    'TRANSFER': ('Medium', 'Transfer with no other leg', 'Record the matching in/out on the other account (same amount, within 3 days)'),
    'AMOUNT': ('Medium', 'Amount column does not equal inflow - outflow', 'Fix the Amount or the inflow/outflow cell'),
    'BOTH': ('Medium', 'Inflow and outflow on one line', 'Split into two lines'),
    'NOGL': ('Low', 'No GL group', 'Classify the line (GL group)'),
}


def num(v):
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.replace(',', '').strip())
        except ValueError:
            return None
    return None


def parse(path):
    wb = load_workbook(path, read_only=True, data_only=True)
    out = []
    for sh in SHEETS:
        rows = list(wb[sh].iter_rows(values_only=True))
        for hr in range(6):
            h = [str(x).strip().lower() if x is not None else '' for x in rows[hr]]
            if any(d in h for d in DATE) and any(o in h for o in OUT) and any(i in h for i in IN):
                break
        else:
            raise SystemExit(f'{sh}: header row not found')
        last = lambda names: max((i for i, x in enumerate(h) if x in names), default=None)   # USD sheet: second pair = AED
        di = next(h.index(d) for d in DATE if d in h)
        oi, ii, bi = last(OUT), last(IN), last(['balance'])
        ai = last(['amount', '`'])
        gi = next((i for i, x in enumerate(h) if x.startswith('gl group') or x == 'gl-group' or x == 'category'), None)
        de = next((i for i, x in enumerate(h) if x == 'description'), None)
        pi = next((i for i, x in enumerate(h) if x in ('party name', 'customer name', 'coustmer name')), None)
        for n, r in enumerate(rows[hr + 1:], start=hr + 2):
            g = lambda i: r[i] if i is not None and i < len(r) else None
            o, i_ = num(g(oi)) or 0.0, num(g(ii)) or 0.0
            if not o and not i_:
                continue
            net = round(i_ - abs(o) if o else i_, 2)
            d = g(di)
            d = d if isinstance(d, datetime) else None
            out.append(dict(sheet=sh, row=n, date=d, desc=str(g(de) or '').strip(), inflow=i_, outflow=abs(o), net=net,
                            both=bool(o and i_), amount=num(g(ai)), balance=num(g(bi)), gl=str(g(gi) or '').strip(),
                            party=str(g(pi) or '').strip(), has_gl=gi is not None))
    return out


def key(x):
    return (x['sheet'], x['date'].date() if x['date'] else None, x['net'], re.sub(r'\s+', ' ', x['desc'].lower()))


def main():
    new, old = parse(sys.argv[1]), parse(sys.argv[2])
    flags = []
    flag = lambda code, x, detail='': flags.append(dict(code=code, **x, detail=detail))

    # 1. line checks, in sheet order
    prev_bal = {}
    seen = Counter()
    for x in new:
        if not x['date']:
            flag('NODATE', x)
        elif x['date'] > TODAY:
            flag('FUTURE', x)
        if x['both']:
            flag('BOTH', x)
        if x['amount'] is not None and abs(x['amount'] - x['net']) > 0.01:
            flag('AMOUNT', x, f"Amount {x['amount']:,.2f} vs inflow - outflow {x['net']:,.2f}")
        if x['balance'] is not None:
            p = prev_bal.get(x['sheet'])
            if p is not None and abs(p + x['net'] - x['balance']) > 0.01:
                flag('BALANCE', x, f"expected {p + x['net']:,.2f}, sheet shows {x['balance']:,.2f} (diff {x['balance'] - p - x['net']:,.2f})")
            prev_bal[x['sheet']] = x['balance']
        if not x['date'] or x['date'] <= CUT:
            continue   # up to 31-Oct PG Funds agrees with PGRE (reconciled); duplicates/classification only matter after
        k = key(x) + (x['party'].lower(),)
        seen[k] += 1
        if seen[k] > 1 and abs(x['net']) >= 100:   # bank charges (1.00 / 0.05 VAT) legitimately repeat
            flag('DUP', x, f'occurrence {seen[k]} - check the bank statement has it {seen[k]} times')
        if x['has_gl'] and not x['gl']:
            flag('NOGL', x)

    # 2. changes against the previous file (multiset by sheet/date/amount/description)
    cn, co = Counter(map(key, new)), Counter(map(key, old))
    old_last = {s: max((x['date'] for x in old if x['sheet'] == s and x['date'] and x['date'] <= TODAY), default=None) for s in SHEETS}
    left = co - cn
    for x in old:
        k = key(x)
        if left[k] > 0:
            left[k] -= 1
            flag('EDITED', dict(x, row=f"{x['row']} (previous file)"), 'in the previous file, not in this one')
    added = cn - co
    for x in new:
        k = key(x)
        if added[k] > 0:
            added[k] -= 1
            ol = old_last.get(x['sheet'])
            if x['date'] and ol and x['date'] < ol - timedelta(days=3):
                flag('LATE', x, f"previous file already ran to {ol:%d-%b-%Y}")

    # 3. transfers after the cut-off need a leg on another account
    post = [x for x in new if x['date'] and x['date'] > CUT]
    pool = defaultdict(list)
    for x in post:
        pool[round(abs(x['net']), 2)].append(x)
    for x in post:
        if TRANSFER.search(x['gl'] + ' ' + x['desc']) and 'reten' not in x['gl'].lower():
            if not any(y['sheet'] != x['sheet'] and abs(y['net'] + x['net']) < 0.01 and abs((y['date'] - x['date']).days) <= 3
                       for y in pool[round(abs(x['net']), 2)]):
                flag('TRANSFER', x)

    # 4. post cut-off lines vs PGRE (posted), bank / escrow sheets and the group cash book
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from ro import call
    accs = sorted({a for v in SHEETS.values() if v for a in v})
    L = call('account.move.line', 'search_read', [('account_id', 'in', accs), ('parent_state', '=', 'posted'), ('date', '>', CUT.strftime('%Y-%m-%d'))],
             ['id', 'move_id', 'date', 'account_id', 'name', 'ref', 'partner_id', 'balance'], context={'allowed_company_ids': [1, 2, 3, 4, 5, 6, 7]})
    for sh, ids in SHEETS.items():
        if not ids:
            continue
        g = sorted((y for y in L if y['account_id'][0] in ids), key=lambda y: y['date'])
        used = set()
        for x in sorted((x for x in post if x['sheet'] == sh), key=lambda x: x['date']):
            if 'reten' in x['gl'].lower():
                continue   # PGRE books retention as one month-end transfer
            m = next((y for y in g if y['id'] not in used and abs(round(y['balance'], 2) - x['net']) < 0.005
                      and abs((datetime.strptime(y['date'], '%Y-%m-%d') - x['date']).days) <= 7), None)
            if m:
                used.add(m['id'])
            else:
                flag('NOT_PGRE', x)
        for y in g:
            if y['id'] not in used and 'reten' not in f"{y['name']} {y['ref']}".lower():
                d = datetime.strptime(y['date'], '%Y-%m-%d')
                flag('PGRE_ONLY', dict(sheet=sh, row=y['move_id'][1], date=d, desc=' / '.join(str(v) for v in (y['name'], y['ref'], y['partner_id'] and y['partner_id'][1]) if v),
                                       inflow=max(y['balance'], 0), outflow=max(-y['balance'], 0), net=round(y['balance'], 2), gl='', party=''),
                     f"PGRE line {y['id']}")

    order = list(CHECKS)
    flags.sort(key=lambda f: (order.index(f['code']), f['sheet'], f['date'] or datetime.min))
    os.makedirs(sys.argv[3], exist_ok=True)
    rows = [[CHECKS[f['code']][0], CHECKS[f['code']][1], f['sheet'], str(f['row']), f['date'].strftime('%Y-%m-%d') if f['date'] else '',
             f['desc'][:120], f['inflow'] or '', f['outflow'] or '', f.get('gl', '')[:40], f['detail'], CHECKS[f['code']][2]] for f in flags]
    pd.DataFrame(rows, columns=['Severity', 'Check', 'PG Funds sheet', 'Row / entry', 'Date', 'Description', 'Inflow', 'Outflow',
                                'GL group', 'Detail', 'What to do']).to_csv(os.path.join(sys.argv[3], 'pgf_flags.csv'), index=False)
    json.dump({'file': os.path.basename(sys.argv[1]), 'prev': os.path.basename(sys.argv[2]), 'rows': rows,
               'lines': len(new), 'checks': {c: [s, t, w] for c, (s, t, w) in CHECKS.items()}},
              open(os.path.join(sys.argv[3], 'pgf_flags.json'), 'w'), default=str)
    print('lines', len(new), 'previous', len(old), 'flags', len(flags))
    print(pd.Series([CHECKS[f['code']][1] for f in flags]).value_counts().to_string())
    print(pd.crosstab(pd.Series([f['sheet'] for f in flags], name='sheet'), pd.Series([f['code'] for f in flags], name='check')).to_string())


if __name__ == '__main__':
    main()
