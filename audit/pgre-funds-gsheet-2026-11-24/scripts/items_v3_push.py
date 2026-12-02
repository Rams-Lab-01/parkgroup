"""Write items_v3.json into a PGRE FUNDS spreadsheet (ITEMS rows + PG FUNDS vs PGRE balances/formulas), then verify.

Keeps every "Done? = Yes" + note a person typed on a line item (matched by sheet/date/amount, or PGRE line id).
Simulate: the sheet's formulas equal a Python twin on the current LEDGER. Verify: on LEDGER caught up to PGRE (baseline read),
LEDGER + open items equals the PG Funds balance of every sheet to the cent.
usage (VPS): python3 items_v3_push.py <spreadsheetId> items_v3.json [--verify-only]
"""
import json, sys, time, urllib.parse
from datetime import date, timedelta
import audit_trail as A

SID, J = sys.argv[1], json.load(open(sys.argv[2]))
U = f'https://sheets.googleapis.com/v4/spreadsheets/{SID}'
get = lambda r, o='UNFORMATTED_VALUE': A.api(U + '/values/' + urllib.parse.quote(r) + f'?valueRenderOption={o}&dateTimeRenderOption=SERIAL_NUMBER').get('values', [])
clean = lambda v: ("'" + v) if isinstance(v, str) and v[:1] in '=+-@' else v
serial = lambda d: (date.fromisoformat(d) - date(1899, 12, 30)).days
G, BAL = J['groups'], J['balances']
RETACC = {'PBR1-Escrow-RAK Retention': [4651], 'PBR2-Escrow-MSHQ Retention': [4261], 'PRY-UBL (IC3) Retention': [6753]}
accs_of = lambda sh: G.get(sh) or RETACC[sh]


def sumifs(accs, *crit):
    return '+'.join('SUMIFS(LEDGER!$J:$J,LEDGER!$K:$K,%d%s)' % (a, ''.join(',' + c for c in crit)) for a in accs)


def write():
    # carry over a person's Done? = Yes + note on line items
    old = get('ITEMS!A5:L1000')
    keep = {}
    for r in old:
        r = r + [''] * (12 - len(r))
        if r[9] != 'Yes':
            continue
        if r[2] == 'In PGRE, not in PG Funds' and r[7]:
            keep[('L', int(r[7]))] = (r[9], r[11])
        elif r[2] == 'In PG Funds, not in PGRE' and isinstance(r[3], (int, float)):
            keep[('P', r[0], int(r[3]), round(float(r[4]), 2))] = (r[9], r[11])
    rows, kept, ret_row = [], 0, {}
    for i, it in enumerate(J['rows']):
        k = 5 + i
        sh, typ, accs = it['sheet'], it['typ'], accs_of(it['sheet'])
        status_simple = f'=IF($J{k}="Yes","Done",IF(ABS($E{k})<0.005,"Agrees","Open"))'
        done, note, H, N = '', '', '', ''
        if typ == 'Opening difference at 31-Oct':
            crit = 'LEDGER!$A:$A,"<="&$C$2'
            E = f'=ROUND($N{k}-({sumifs(accs, crit)}),2)'
            I, N = status_simple, it['typed']
        elif typ == 'Retention for the month':
            c1, c2 = f'LEDGER!$A:$A,">="&(EOMONTH($D{k},-1)+1)', f'LEDGER!$A:$A,"<="&$D{k}'
            E = f'=ROUND($N{k}-({sumifs(accs, c1, c2)}),2)'
            I, N = status_simple, it['typed']
            ret_row[(sh, it['date'])] = k
        elif typ == 'Retention for the month (escrow side)':
            E, I = f'=-$E${ret_row[(RS[sh], it["date"])]}', status_simple
        elif typ == 'In PG Funds, not in PGRE':
            E = it['amount']
            cnt = '+'.join(f'COUNTIFS(LEDGER!$K:$K,{a},LEDGER!$J:$J,">="&($E{k}-0.005),LEDGER!$J:$J,"<="&($E{k}+0.005),'
                           f'LEDGER!$U:$U,">"&$E$2,LEDGER!$A:$A,">="&($D{k}-7),LEDGER!$A:$A,"<="&($D{k}+7),LEDGER!$W:$W,"<>Not posted")' for a in accs)
            I = (f'=IF($J{k}="Yes","Done",IF(({cnt})>=COUNTIFS($A$5:$A{k},$A{k},$C$5:$C{k},$C{k},$E$5:$E{k},$E{k},$J$5:$J{k},"<>Yes"),'
                 f'"Cleared by PGRE","Open"))')
            kk = ('P', sh, serial(it['date']), round(it['amount'], 2))
            if kk in keep:   # PGRE still lacks the line on every account of the sheet: keep the note, reset the tick
                _, n0 = keep.pop(kk); kept += 1
                note = ('Was ticked Done before 01-Dec' + (': ' + str(n0) if n0 not in ('', '-') else '') +
                        '. PGRE still has no such line on the accounts of this sheet, so it counts again.')
        else:   # In PGRE, not in PG Funds
            H = it['line_id']
            E = f'=IF(COUNTIFS(LEDGER!$R:$R,$H{k},LEDGER!$W:$W,"<>Not posted")>0,-SUMIFS(LEDGER!$J:$J,LEDGER!$R:$R,$H{k}),{it["amount"]})'
            # posted in LEDGER -> Open; cancelled in PGRE after the baseline -> Cleared; absent, or LEDGER still on an older
            # draft state (sync behind the baseline read) -> Not synced yet (counted 0 until LEDGER holds it)
            I = (f'=IF($J{k}="Yes","Done",IF(COUNTIFS(LEDGER!$R:$R,$H{k},LEDGER!$W:$W,"<>Not posted")>0,"Open",'
                 f'IF(COUNTIFS(LEDGER!$R:$R,$H{k},LEDGER!$W:$W,"Not posted",LEDGER!$U:$U,">"&$E$2)>0,"Cleared in PGRE","Not synced yet")))')
            if ('L', H) in keep:
                done, note = keep.pop(('L', H)); kept += 1
        rows.append([sh, accs[0], typ, it['date'], E, clean(it['ref']), clean(it['detail']), H, I, done, f'=IF($I{k}="Open",$E{k},0)',
                     clean(note), "'" + ','.join(map(str, accs)), N])
    n = len(rows)
    b = J['baseline']
    hdr = [
        ['Reconciling items - PG Funds (treasury file) vs PGRE, per PG Funds sheet. Cut-off:', '', '=DATE(2026,10,31)',
         'Baseline (PGRE read, UTC):', f'=DATE({b[:4]},{int(b[5:7])},{int(b[8:10])})+TIME({int(b[11:13])},{int(b[14:16])},{int(b[17:19])})',
         '', '', '', f'=COUNTIF(I5:I{4 + n},"Open")&" open items"', 'Open total:', f'=SUM(K5:K{4 + n})', '', 'PG Funds file:', 'PGD-Funds.xlsx saved 01-Dec-2026 15:14 UTC'],
        ['PG Funds balance = PGRE (LEDGER) + Open amount, per sheet. Opening difference = PG Funds at 31-Oct (col N, typed) - PGRE up to 31-Oct (live). '
         'Retention: PG Funds month total (col N) - PGRE month-end entry (live); the escrow row mirrors it. Line items: a PG Funds line clears when PGRE '
         'posts the same amount on one of the sheet\'s accounts (col M) within 7 days after the baseline (one line clears one item); a PGRE line clears '
         'when PGRE cancels it; "Not synced yet" = PGRE has it, LEDGER not yet (counted 0). Done? = Yes for anything settled another way.'],
        ['PG Funds sheet', 'PGRE account ID', 'Type', 'Date', 'Amount (PG Funds - PGRE)', 'Reference', 'Detail', 'PGRE line ID', 'Status', 'Done?',
         'Open amount', 'Note', 'PGRE accounts of this sheet', 'PG Funds figure (typed)']]
    data = [{'range': 'ITEMS!A2:N4', 'values': hdr}, {'range': f'ITEMS!A5:N{4 + n}', 'values': rows}]
    A.api(U + '/values:batchClear', {'ranges': ['ITEMS!A2:N1000']}, 'POST')
    A.api(U + '/values:batchUpdate', {'valueInputOption': 'USER_ENTERED', 'data': data}, 'POST')

    # PG FUNDS vs PGRE: balances at the PG Funds file, group sums, status of accounts counted under another sheet
    D = [int(r[0]) if r and str(r[0]).isdigit() else None for r in get("'PG FUNDS vs PGRE'!D5:D45")]
    primary = {accs_of(sh)[0]: sh for sh in BAL}
    member = {a: sh for sh in BAL for a in accs_of(sh)[1:]}
    upd = [{'range': "'PG FUNDS vs PGRE'!C2", 'values': [['=DATE(2026,12,1)']]},
           {'range': "'PG FUNDS vs PGRE'!E2", 'values': [['Source: PGD-Funds.xlsx (treasury live file, saved 01-Dec-2026 15:14 UTC). Open items: sheet ITEMS. '
                                                         'Sheets kept on several PGRE accounts are compared as one (ITEMS col M).']]}]
    for i, a in enumerate(D):
        r = 5 + i
        if a in primary:
            sh = primary[a]
            upd += [{'range': f"'PG FUNDS vs PGRE'!E{r}:F{r}", 'values': [[sh, BAL[sh]]]},
                    {'range': f"'PG FUNDS vs PGRE'!I{r}", 'values': [['=' + '+'.join(f'SUMIFS(LEDGER!$J:$J,LEDGER!$K:$K,{x})' for x in accs_of(sh))]]},
                    {'range': f"'PG FUNDS vs PGRE'!K{r}", 'values': [[f'=IF(F{r}="","Not in PG Funds",IF(ABS(J{r})<0.005,"Agrees","Moved since upload"))']]}]
        elif a in member:
            upd += [{'range': f"'PG FUNDS vs PGRE'!F{r}", 'values': [['']]},
                    {'range': f"'PG FUNDS vs PGRE'!I{r}", 'values': [[f'=SUMIFS(LEDGER!$J:$J,LEDGER!$K:$K,$D{r})']]},
                    {'range': f"'PG FUNDS vs PGRE'!K{r}", 'values': [[f'Counted with {member[a]}']]}]
    upd.append({'range': "'PG FUNDS vs PGRE'!I47", 'values': [['=SUMIFS(I5:I45,F5:F45,"",K5:K45,"Not in PG Funds")']]})
    upd.append({'range': "'PG FUNDS vs PGRE'!K47", 'values': [['=COUNTIF(K5:K45,"Not in PG Funds")&" accounts"']]})
    A.api(U + '/values:batchUpdate', {'valueInputOption': 'USER_ENTERED', 'data': upd}, 'POST')
    print('ITEMS rows', n, 'kept Done/notes', kept, 'not matched', len(keep), list(keep)[:8])


RS = {'PBR1-Escrow-RAK': 'PBR1-Escrow-RAK Retention', 'PBR2-Escrow-MSHQ': 'PBR2-Escrow-MSHQ Retention',
      'PRY-UBL (IC3) Escrow': 'PRY-UBL (IC3) Retention'}


def recompute(led, it):
    """Python twin of the ITEMS formulas: (row, sheet row, E, Status) for every row, from a LEDGER (A:W rows)."""
    cut, base = it[0][2], it[0][4]
    rows = it[3:]
    out, E_of = [], {}
    for i, r in enumerate(rows):
        k = 5 + i
        if not r[0]:
            break
        typ, accs = r[2], [int(a) for a in str(r[12]).split(',')]
        D, N = r[3], r[13]
        L = [x for x in led if int(x[10]) in accs]
        if typ == 'Opening difference at 31-Oct':
            e = round(N - sum(x[9] for x in L if x[0] <= cut), 2)
        elif typ == 'Retention for the month':
            first = D - (date.fromordinal(date(1899, 12, 30).toordinal() + int(D)).day) + 1
            e = E_of[(r[0], D)] = round(N - sum(x[9] for x in L if first <= x[0] <= D), 2)
        elif typ.startswith('Retention for the month (escrow'):
            e = -E_of[(RS[r[0]], D)]
        elif typ == 'In PG Funds, not in PGRE':
            e = r[4]
        else:
            m = [x for x in led if x[17] == r[7]]
            e = -sum(x[9] for x in m) if any(x[22] != 'Not posted' for x in m) else r[4]
        if typ in ('Opening difference at 31-Oct', 'Retention for the month') or typ.startswith('Retention for the month (escrow'):
            st = 'Done' if r[9] == 'Yes' else ('Agrees' if abs(e) < 0.005 else 'Open')
        elif typ == 'In PG Funds, not in PGRE':
            cnt = sum(1 for x in L if e - 0.005 <= x[9] <= e + 0.005 and x[20] > base and abs(x[0] - D) <= 7 and x[22] != 'Not posted')
            rank = sum(1 for q in rows[:i + 1] if q[0] == r[0] and q[2] == r[2] and q[4] == r[4] and q[9] != 'Yes')
            st = 'Done' if r[9] == 'Yes' else ('Cleared by PGRE' if cnt >= rank else 'Open')
        else:
            m = [x for x in led if x[17] == r[7]]
            st = 'Done' if r[9] == 'Yes' else ('Open' if any(x[22] != 'Not posted' for x in m) else
                  'Cleared in PGRE' if any(x[22] == 'Not posted' and x[20] > base for x in m) else 'Not synced yet')
        out.append((k, r, e, st))
    return out


def read():
    led = [r + [''] * (23 - len(r)) for r in get('LEDGER!A2:W20000')]
    led = [r for r in led if isinstance(r[0], (int, float)) and isinstance(r[10], (int, float))]
    return led, [r + [''] * (14 - len(r)) for r in get('ITEMS!A2:N1000')]


def simulate():
    """The sheet's E/I/K must equal the Python twin computed from the sheet's current LEDGER, cell by cell."""
    led, it = read()
    out, bad = recompute(led, it), 0
    for k, r, e, st in out:
        kk = r[4] if st == 'Open' else 0
        if abs(r[4] - e) >= 0.005 or r[8] != st or abs((r[10] or 0) - kk) >= 0.005:
            bad += 1; print('ROW', k, r[0], r[2], 'sheet', r[4], r[8], r[10], 'python', e, st)
    print('rows recomputed', len(out), 'mismatches', bad)
    return bad


def verify():
    """Per PG Funds sheet: LEDGER + open items must equal the PG Funds balance once LEDGER holds PGRE as of the baseline.
    'caught up' = LEDGER with every PGRE line of the baseline read applied (new, changed, posted) and every LEDGER line
    PGRE no longer holds on those accounts zeroed (what the sync does when it runs); ITEMS recomputed on it by the twin."""
    led, it = read()
    base = it[0][4]
    pl = {x[0]: x for v in J['pgre_lines'].values() for x in v}          # id -> [id, amt, acc, 'YYYY-MM-DD']
    accs = {x[2] for x in pl.values()}
    cu, seen = [], set()
    for r in led:
        r = list(r); lid = r[17] if isinstance(r[17], (int, float)) else None
        if lid in pl:
            seen.add(lid); _, amt, acc, d = pl[lid]
            r[0], r[9], r[10], r[22] = serial(d), amt, acc, 'Posted'
            r[20] = min(r[20], base) if isinstance(r[20], (int, float)) else base
        elif int(r[10]) in accs and r[0] > it[0][2] and r[22] != 'Not posted':
            r[9], r[22] = 0, 'Not posted'                                  # moved off / deleted in PGRE
        cu.append(r)
    for lid, (_, amt, acc, d) in pl.items():
        if lid not in seen:
            cu.append([serial(d)] + [''] * 8 + [amt, acc] + [''] * 6 + [lid, '', '', base, '', 'New'])
    bad = 0
    for name, L in (('now', led), ('caught up', cu)):
        opn = {}
        for k, r, e, st in recompute(L, it):
            opn[r[0]] = opn.get(r[0], 0) + (e if st == 'Open' else 0)
        if name == 'now':
            now = {sh: sum(x[9] for x in L if int(x[10]) in accs_of(sh)) + opn.get(sh, 0) for sh in BAL}
            continue
        print('%-28s %16s %16s %16s %10s' % ('PG Funds sheet', 'PG Funds', 'sheet now', 'after catch-up', 'diff'))
        for sh, B in BAL.items():
            rep = sum(x[9] for x in L if int(x[10]) in accs_of(sh)) + opn.get(sh, 0)
            d = round(rep - B, 2)
            bad += abs(d) >= 0.005
            print('%-28s %16.2f %16.2f %16.2f %10.2f %s' % (sh, B, now[sh], rep, d, 'OK' if abs(d) < 0.005 else 'CHECK'))
    vs = {int(r[0]): r for r in get("'PG FUNDS vs PGRE'!D5:H45") if r and isinstance(r[0], (int, float))}
    for sh in BAL:   # the reporting tab must show the same balance as ITEMS + LEDGER now
        h = vs.get(accs_of(sh)[0], [None] * 5)[4]
        if not isinstance(h, (int, float)) or abs(h - now[sh]) >= 0.005:
            bad += 1; print('PG FUNDS vs PGRE H differs', sh, h, round(now[sh], 2))
    errs = [r for r in it if any(isinstance(v, str) and v.startswith('#') for v in r)]
    print('formula errors in ITEMS:', len(errs), errs[:3])
    print('VERIFY', 'PASS' if not bad and not errs else 'FAIL')


if '--verify-only' not in sys.argv:
    write()
    time.sleep(5)
print('SIMULATION', 'PASS' if simulate() == 0 else 'FAIL')
verify()
