"""Reason + bank-line proof for each moved entry: its bank/cash lines and the bank statement row(s) behind them.
Statement rows: PGD-Bank-Reconciliation-Report-17Nov2026.xlsx, tab 'Bank Statement Transactions' (bank's own lines).
A row proves a line when: same bank account (statement label mapped to GL via the 18-Nov register), same amount and
direction, date within 7 days, and the report matched that row to this entry (or no other entry claims it)."""
import openpyxl, json, datetime, collections, os, re
from classify import L, A, kind, classify, d
HERE = os.path.dirname(os.path.abspath(__file__))
REGF = r"C:/Parkgroup Data/reports/PGD-Reconciliation-Correction-Register-LIVE-18Nov2026-TEAM.xlsx"
STMF = r"C:/Parkgroup Data/PGD-Bank-Reconciliation-Report-17Nov2026.xlsx"
lab2gl = {}
REGL = collections.defaultdict(list)  # PGRE bank line id -> register rows that name it
for r in openpyxl.load_workbook(REGF, read_only=True)['REGISTER'].iter_rows(min_row=5, values_only=True):
    if r[0] and r[2] and r[5]: lab2gl[str(r[2]).strip()] = (str(r[3]).strip(), str(r[5]).strip())
    if r[0]:
        for lid in re.findall(r'\d+', str(r[9] or '')):
            REGL[int(lid)].append(dict(id=r[0], action=str(r[6]), rule=str(r[22]), label=str(r[2]).strip(),
                                       rows=re.findall(r'\d+', str(r[13] or '')), reason=str(r[18] or '')))
STM = collections.defaultdict(list)   # (company, gl name) -> rows
for r in openpyxl.load_workbook(STMF, read_only=True)['Bank Statement Transactions'].iter_rows(min_row=5, values_only=True):
    if not r[0] or str(r[0]).strip() not in lab2gl or r[2] is None: continue
    dt = r[2] if isinstance(r[2], datetime.datetime) else datetime.datetime.fromisoformat(str(r[2])[:10])
    STM[lab2gl[str(r[0]).strip()]].append(dict(label=str(r[0]).strip(), row=r[1], date=dt.date(), desc=str(r[3] or '').strip(), amt=float(r[6] or 0),
                                               cp=str(r[9] or '').strip(), status=str(r[12] or ''), matched=str(r[13] or '')))
BYROW = {(s['label'], str(s['row']).split('.')[0]): s for v in STM.values() for s in v}


def register_proof(line_id, amt):
    """Several statement rows behind one bank line, as the 18-Nov register matched them ('NO ENTRY - SUPPORTED').
    Proven only when every register row for the line says supported and the cited rows add up to the line."""
    regs = REGL.get(line_id, [])
    if not regs or any(r['action'] != 'NO ENTRY - SUPPORTED' for r in regs): return None
    rows = [BYROW.get((r['label'], n)) for r in regs for n in r['rows']]
    if not rows or None in rows: return None
    total = round(sum(s['amt'] for s in rows), 2)
    if abs(total - round(amt, 2)) >= 0.01: return None
    return dict(multi=True, reg=', '.join(sorted({r['id'] for r in regs})), rule=', '.join(sorted({r['rule'] for r in regs})),
                label=regs[0]['label'], rows=rows, total=total)


_FM = json.load(open(os.path.join(HERE, 'funds_match.json'))) if os.path.exists(os.path.join(HERE, 'funds_match.json')) else {}


def funds_proof(line_id):
    """Statement row from PGD-Funds (4).xlsx, matched one-to-one by funds_match.py (exact amount, date within 7 days,
    row not used by any other PGRE line). Alaan Card rows are not used: one card statement, lines booked in 4 companies."""
    f = _FM.get(str(line_id))
    if not f or f['status'] != 'matched' or f['gl'] == 'Alaan Card': return None
    s = f['row']
    return dict(row=s['row'], label=f"PGD-Funds sheet {s['sheet']}", date=datetime.date.fromisoformat(s['date']), desc=s['desc'],
                cp=' / '.join(x for x in (s['party'], s['gl']) if x), amt=s['amt'])


def glname(aid):
    a = A[aid]; n = a['name'].strip(); return [n, f"{a['code']} {n}"] if a['code'] else [n]
def proof(m):
    co = m['company_id'][1].strip(); out = []
    for l in L[m['id']]:
        if kind(l['account_id'][0]) not in ('bank', 'cash', 'card'): continue
        amt = l['debit'] - l['credit']; ld = datetime.date.fromisoformat(l['date'])
        rows = next((STM[(co, g)] for g in glname(l['account_id'][0]) if (co, g) in STM), None)
        hit = None
        if rows is not None:
            cand = [s for s in rows if abs(s['amt'] - amt) < 0.005 and abs((s['date'] - ld).days) <= 7]
            named = [s for s in rows if abs(s['amt'] - amt) < 0.005 and m['name'] in s['matched']]  # report matched it by name, any date
            hit = next((s for s in cand if m['name'] in s['matched']), None) or \
                  next((s for s in cand if not s['matched'] or s['status'] != 'MATCHED'), None) or \
                  (named[0] if named else None)
        # cash lines are never searched for a cash-book line: owner rule 19-Nov-2026 (receipt: nothing; payment: signed voucher)
        hit = hit or register_proof(l['id'], amt) or funds_proof(l['id'])
        out.append(dict(account=A[l['account_id'][0]]['name'].strip(), side='Dr (money in)' if amt > 0 else 'Cr (money out)', amount=abs(amt),
                        date=l['date'], label=l['name'] or '', covered=rows is not None, stmt=hit))
    return out
def reason(m, legs):
    cat = classify(m)[3:]
    others = [l for l in L[m['id']] if kind(l['account_id'][0]) not in ('bank', 'cash', 'card')]
    contra = '; '.join(f"{'Dr' if l['debit'] else 'Cr'} {A[l['account_id'][0]]['name'].strip()} {max(l['debit'], l['credit']):,.2f}" for l in others) or 'other bank/cash account'
    return f"Its money lines are on {', '.join(sorted({g['account'] for g in legs}))} ({cat}); the other side is {contra}."
def note(m, new_journal, attachments=0):
    legs = proof(m)
    lines = [f"Moved from Journal Voucher ({m['name']}) to {new_journal} on 19-Nov-2026. Lines and amounts are unchanged.",
             f"Reason: {reason(m, legs)} An entry that moves money on a bank/cash account belongs in that journal, not in Journal Voucher.",
             "Proof from the bank lines:"]
    for g in legs:
        s = g['stmt']
        if s and s.get('multi'):  # one line backed by several statement rows (18-Nov register)
            lines.append(f"- {g['account']} {g['side']} AED {g['amount']:,.2f} on {datetime.date.fromisoformat(g['date']):%d-%b-%Y}"
                         f"{' - ' + g['label'] if g['label'] else ''}: {len(s['rows'])} bank statement rows ({s['label']}) totalling "
                         f"AED {s['total']:,.2f}, matched in register {s['reg']} ({s['rule']}):")
            lines += [f"    row {x['row']}, {x['date']:%d-%b-%Y}, {x['desc']}{' - ' + x['cp'] if x['cp'] else ''}, AED {x['amt']:,.2f}"
                      for x in s['rows'][:25]]
            if len(s['rows']) > 25: lines.append(f"    ... and {len(s['rows']) - 25} more rows (listed in register {s['reg']}).")
            continue
        gap = (s['date'] - datetime.date.fromisoformat(g['date'])).days if s else 0
        is_cash = bool(re.search(r'cash|petty', g['account'], re.I))
        if s:
            p = (f"{'cash book' if is_cash else 'bank statement'} row {s['row']} ({s['label']}), "
                 f"{s['date']:%d-%b-%Y}, {s['desc']}{' - ' + s['cp'] if s['cp'] else ''}, AED {s['amt']:,.2f}"
                 + (f" (statement date {abs(gap)} days {'after' if gap > 0 else 'before'} the entry)" if abs(gap) > 7 else ''))
        elif is_cash and 'receipt' in classify(m):
            p = f"cash receipt - no statement or cash-book line is required ({CASH_RULE})"
        elif is_cash:
            p = f"cash payment - no statement or cash-book line is required, only the voucher signed by the recipient ({CASH_RULE})"
        else:
            p = 'NO STATEMENT ROW FOUND for this bank line'
        lines.append(f"- {g['account']} {g['side']} AED {g['amount']:,.2f} on {datetime.date.fromisoformat(g['date']):%d-%b-%Y}"
                     f"{' - ' + g['label'] if g['label'] else ''}: {p}.")
    cash_unproven = [g for g in legs if not g['stmt'] and re.search(r'cash|petty', g['account'], re.I)]
    if cash_unproven and 'receipt' in classify(m):
        lines.append(f"Attachment: {attachments} document(s) attached." if attachments else "Attachment: none (not required for a cash receipt).")
    elif cash_unproven:
        lines.append(f"Attachment: {attachments} document(s) attached - the voucher signed by the recipient (the system cannot check the signature)."
                     if attachments else "Attachment: NONE - the voucher signed by the recipient must be attached.")
    else:
        lines.append(f"Attachment: {attachments} document(s) attached." if attachments else "Attachment: none on this entry.")
    return lines, legs


CASH_RULE = 'owner rule 19-Nov-2026'


def requirement(m, legs, attachments):
    """What is still needed before the entry counts as proven (owner rule 19-Nov-2026), or None.
    Bank/card line: a statement row. Cash payment: a statement row OR an attached voucher signed by the
    recipient (the system cannot see the signature). Cash receipt: nothing."""
    cat = classify(m)
    unproven = [g for g in legs if not g['stmt']]
    if not unproven: return None
    cash = all(re.search(r'cash|petty', g['account'], re.I) for g in unproven)
    if cash and 'receipt' in cat: return None
    if cash and 'payment' in cat:
        return None if attachments else ("A cash payment needs no statement line, only the voucher signed by the recipient. "
                                         "This entry has no attachment. Please attach the voucher signed by the recipient.")
    return ("No bank statement line on file proves this entry. Please put the statement line (row, date, amount) "
            "on the entry so it is proven like the other bank entries.")
if __name__ == '__main__':
    M = {m['id']: m for m in d['moves']}
    ids = json.load(open(os.path.join(HERE, 'safe_ids.json')))
    c = collections.Counter()
    for i in ids:
        legs = proof(M[i]); c['entries'] += 1
        c['all legs proven' if all(g['stmt'] for g in legs) else ('some legs unproven' if any(g['stmt'] for g in legs) else 'no leg proven')] += 1
    print(dict(c))
    print('\n'.join(note(M[20893], 'Bank Payments')[0]))
