"""Owner 19-Nov: admin fee and other fees are invoiced separately, but a client may pay them (and an installment) in ONE transfer,
so a fee posting is judged at CLIENT / UNIT level around the date, on the bank statement itself.  Read-only.

For every flagged duplicate on a bank account (cash excluded - no statement):
  unit     = the unit named in the PGRE entry ("Admin fee received for unit 307 PBR1"); entries are read by id (names repeat across companies)
  bank     = statement lines of that account for that unit (unit column of PGD-Funds), +/-30 days -> the client(s) who paid
  pgre     = posted entries on the bank GL +/-30 days for that client (partner) + entries without partner that name the same unit
  invoices = the client's customer invoices due +/-45 days (what was asked to be paid)
Verdict: SUPPORTED if bank == all PGRE (the transfer covers every posting); DUPLICATE if bank == PGRE without the entry under test;
         otherwise CHECK DOCUMENT. Output evidence/fee_check.pkl"""
import sys, re, xmlrpc.client, pandas as pd
sys.path.insert(0, r'C:\Parkgroup Data\audit\bank-recon-correction-register-2026-11-18\scripts')
from pgre_draft import creds
url, db, login, key = creds()
uid = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/common').authenticate(db, login, key, {})
MP = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/object', allow_none=True)
def X(m, meth, *a, **k):
    assert meth in {'search_read', 'read'}; return MP.execute_kw(db, uid, key, m, meth, list(a), k)
E = r'C:\Parkgroup Data\audit\bank-recon-recheck-2026-11-19\evidence'
M = pd.read_pickle(E + r'\match.pkl'); B, P = M['bank'], M['pgre']; F = pd.read_pickle(E + r'\final.pkl')
CASH = 'Cash Account - group cash book'
DUP = F[F.final.isin(['CANCEL CONFIRMED', 'DECIDE ONE OF TWO']) & F.line_id.isin(P.id)]
accs = set(P[P.id.isin(DUP.line_id)].Account) - {CASH}
mids = sorted(P[P.Account.isin(accs)].move_id.unique().tolist()); REF = {}
for i in range(0, len(mids), 500):
    for m in X('account.move', 'read', mids[i:i + 500], fields=['ref']): REF[m['id']] = str(m['ref'] or '')
P['mref'] = P.move_id.map(REF)
UNIT = lambda s: (re.search(r'\bu(?:n)?it\s*#?\s*(\d{3,4})\b', str(s), re.I) or [None, None])[1]
P['unit'] = P.mref.map(UNIT)
B['u'] = pd.to_numeric(B.unit, errors='coerce').astype('Int64').astype(str)
TITLES = {'mr', 'mrs', 'ms', 'miss', 'dr'}
def toks(s): return {t for t in re.sub(r'[^a-z ]', ' ', str(s or '').lower()).split() if len(t) > 2 and t not in TITLES}
def same_client(a, b): return len(toks(a) & toks(b)) >= 2
out = []
for d in DUP.itertuples():
    x = P[P.id == d.line_id].iloc[0]
    if x.Account == CASH: continue
    base = dict(line_id=x.id, move=x.move, date=x.date, amount=x.balance, account=x.Account, ref=x.mref, unit=x.unit)
    W = lambda df: (df.date - x.date).abs().dt.days <= 30
    fee = x.balance > 0 and (bool(re.search(r'admin|fee|customer collection|oqood|dld', x.mref, re.I)) or bool(x.unit))
    if not fee:
        out.append(dict(base, verdict='NOT A FEE - statement count test applies', flagged=True)); continue
    if x.unit:      # client(s) = who paid for that unit on the statement
        seed = B[(B.Account == x.Account) & W(B) & (B.u == x.unit)]
    else:           # no unit number: client(s) = partner of the same-amount entry kept that day
        kp = P[(P.Account == x.Account) & (P.balance == x.balance) & P.partner_id_n.notna() & ((P.date - x.date).abs().dt.days <= 3)].partner_id_n
        seed = B[(B.Account == x.Account) & W(B) & B.party.map(lambda s: any(same_client(c, s) for c in kp))]
    clients = [c for c in P[(P.Account == x.Account) & W(P) & P.partner_id_n.notna()].partner_id_n.unique() if any(same_client(c, s) for s in seed.party)]
    # client level on both sides: every transfer of the client (any unit) and every posting for the client or for the client's units
    bw = B[(B.Account == x.Account) & W(B) & (B.bid.isin(seed.bid) | B.party.map(lambda s: any(same_client(c, s) for c in clients)))]
    units = set(bw.u) - {'<NA>'}
    pw = P[(P.Account == x.Account) & W(P) & (P.partner_id_n.isin(clients) | (P.partner_id_n.isna() & P.unit.isin(units)) | (P.id == x.id))]
    bt, pt = round(bw.amount.sum(), 2), round(pw.balance.sum(), 2)
    inv = X('account.move', 'search_read', [['move_type', '=', 'out_invoice'], ['state', '=', 'posted'], ['partner_id.name', 'in', clients],
             ['invoice_date_due', '>=', str((x.date - pd.Timedelta(days=45)).date())], ['invoice_date_due', '<=', str((x.date + pd.Timedelta(days=45)).date())]],
            fields=['name', 'invoice_date_due', 'amount_total', 'payment_state']) if clients else []
    part, nop = pw[pw.partner_id_n.notna()], pw[pw.partner_id_n.isna()]
    ev = (f"Client {', '.join(clients) or 'not named in PGRE'} (unit {', '.join(sorted(units)) or x.unit or '-'}), +/-30 days of {x.date:%d-%b-%Y}: "
          f"statement {len(bw)} transfer(s) {bt:,.2f} ("
          + '; '.join(f'row {r} {dd:%d-%b-%y} {a:,.2f}' for r, dd, a in zip(bw.row, bw.date, bw.amount)) + f"); PGRE {len(pw)} posting(s) {pt:,.2f} ("
          + '; '.join(f'{m} {dd:%d-%b-%y} {a:,.2f}' + ('' if isinstance(pn, str) else ' no partner') for m, dd, a, pn in zip(pw.move, pw.date, pw.balance, pw.partner_id_n)) + ')'
          + (f"; invoices due: " + '; '.join(f"{i['name']} {i['invoice_date_due']} {i['amount_total']:,.2f}" for i in inv) if inv else ''))
    rows = []
    if len(bw) and abs(bt - pt) <= 0.20:
        rows = [(x.id, 'SUPPORTED', '')]
    elif len(bw) and len(part) and abs(bt - part.balance.sum()) <= 0.20 and len(nop):
        used = set()                      # the client's own receipts equal the statement -> every no-partner posting is a second posting
        for n in nop.sort_values('date').itertuples():
            k = part[(part.balance == n.balance) & ~part.id.isin(used)]
            again = not len(k)
            if again: k = part[part.balance == n.balance]          # third posting of the same transfer
            k = k.iloc[(k.date - n.date).abs().argsort()[:1]] if len(k) else k
            if len(k) and not again: used.add(k.id.iloc[0])
            rows.append((n.id, 'DUPLICATE', f'{k.move.iloc[0]} ({k.date.iloc[0]:%d-%b-%Y})' + (' - posted a third time' if again else '') if len(k) else ''))
    elif len(bw) and not len(part) and len(nop) > len(bw) and nop.balance.nunique() == 1 and abs(bt - nop.balance.iloc[0] * len(bw)) <= 0.20:
        rows = [(n.id, 'DECIDE ONE OF TWO', '; '.join(m for m in nop.move if m != n.move)) for n in nop.itertuples()]
    else:
        rows = [(x.id, f'CHECK DOCUMENT - PGRE {pt:,.2f} vs client transfers {bt:,.2f}', '')]
    for lid, v, keep in rows:
        y = P[P.id == lid].iloc[0]
        out.append(dict(line_id=lid, move=y.move, date=y.date, amount=y.balance, account=y.Account, ref=y.mref, unit=y.unit,
                        client=', '.join(clients) or None, verdict=v, kept=keep, evidence=ev, flagged=lid in set(DUP.line_id)))
O = pd.DataFrame(out).drop_duplicates('line_id'); O.to_pickle(E + r'\fee_check.pkl')
pd.set_option('display.width', 260); pd.set_option('display.max_colwidth', 90)
print(O.verdict.value_counts().to_string())
print(O[['move', 'date', 'amount', 'unit', 'client', 'kept', 'flagged', 'verdict']].to_string())
