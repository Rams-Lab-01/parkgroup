"""Mapping test in LIVE PGRE, one operating account at a time (owner 24 Nov: "you directly post and once verified delete
and go to next account"; "make sure je created on each account will be cancelled also").

Per account: post an AED 1.00 JV (Dr account / Cr company Bank Suspense, ref 'SYNC TEST - delete', dated today)
-> wait until both sheets show it (New, 1.00, right PG Funds account) -> reset to draft + cancel -> wait until both sheets
show it 'Not posted' 0.00 -> keep it cancelled >= 4 min (the Odoo 19 mirror polls every 2 min and cancels its copy)
-> delete it. Stops at the first failure; an entry that cannot be deleted stays cancelled.
Writes are limited to account.move records this script created. Every step goes to evidence/synctest_log.csv.
usage: python synctest_run.py [account_id ...]   (default: all 9 operating accounts)
"""
import sys, time, csv, datetime, xmlrpc.client, os
sys.path.insert(0, r'C:\Parkgroup Data\audit\bank-recon-correction-register-2026-11-18\scripts')
from pgre_draft import creds
from synctest import sheets, OPS
from pgd_ledger import PGF

CO = {4641: 3, 4642: 3, 4259: 4, 6510: 6, 6504: 1, 717: 2, 2375: 7, 2165: 7, 2206: 7}
JV = {3: 50, 4: 20, 6: 70, 1: 10, 2: 40, 7: 30}            # 'Journal Voucher' (general) journal per company
SUSP = {3: 886, 4: 382, 6: 1222, 1: 214, 2: 718, 7: 2185}  # company Bank Suspense Account
REF, TODAY = 'SYNC TEST - delete', '2026-11-24'
LOG = os.path.join(os.path.dirname(__file__), '..', 'evidence', 'synctest_log.csv')

url, db, login, key = creds()
uid = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/common').authenticate(db, login, key, {})
M = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/object', allow_none=True)
mine = set()


def rpc(method, args, co, model='account.move', **kw):
    if method not in ('search_read', 'search_count', 'read'):
        assert method == 'create' or {(model, i) for i in args[0]} <= mine or (model == 'account.move' and set(args[0]) <= mine), \
            'write outside this test'
    try:
        return M.execute_kw(db, uid, key, model, method, args, {**kw, 'context': {'allowed_company_ids': [co]}})
    except xmlrpc.client.Fault as e:
        if 'cannot marshal None' in e.faultString:   # button ran and committed; Odoo only fails to send back None
            return None
        raise


def log(*row):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    new = not os.path.exists(LOG)
    with open(LOG, 'a', newline='') as f:
        w = csv.writer(f)
        if new:
            w.writerow(['utc', 'account', 'pg_funds', 'move_id', 'move', 'step', 'detail'])
        w.writerow([datetime.datetime.utcnow().isoformat(timespec='seconds'), *row])
    print(*row, flush=True)


def wait_sheets(line_id, status, net, pgf, limit=420):
    t0 = time.time()
    while time.time() - t0 < limit:
        s = sheets([line_id]); r = s.get(str(line_id), {})
        ok = all(k in r and r[k]['rows'] == 1 and (r[k]['status'] or '') == status and abs(float(r[k]['net'] or 0) - net) < 0.005
                 for k in ('pgre', 'pgd')) and r['pgd']['pgf'] == pgf
        if ok:
            return True, s.get('_funds_available'), round(time.time() - t0)
        time.sleep(20)
    return False, r, round(time.time() - t0)


def run(acc):
    co, pgf = CO[acc], PGF[acc][1]
    mid = rpc('create', [{'move_type': 'entry', 'journal_id': JV[co], 'date': TODAY, 'ref': REF, 'line_ids': [
        (0, 0, {'account_id': acc, 'name': 'SYNC TEST', 'debit': 1.0, 'credit': 0.0}),
        (0, 0, {'account_id': SUSP[co], 'name': 'SYNC TEST', 'debit': 0.0, 'credit': 1.0})]}], co)
    mine.add(mid)
    rpc('action_post', [[mid]], co)
    mv = rpc('read', [[mid], ['name', 'state', 'line_ids']], co)[0]
    line = M.execute_kw(db, uid, key, 'account.move.line', 'search_read', [[('move_id', '=', mid), ('account_id', '=', acc)]],
                        {'fields': ['id'], 'context': {'allowed_company_ids': [co]}})[0]['id']
    log(acc, pgf, mid, mv['name'], 'posted', f"state={mv['state']} line={line}")

    ok, info, secs = wait_sheets(line, 'New', 1.0, pgf)
    log(acc, pgf, mid, mv['name'], 'verify posted', f"{'PASS' if ok else 'FAIL'} after {secs}s funds_available={info if ok else ''} {'' if ok else info}")
    rpc('button_draft', [[mid]], co)
    rpc('button_cancel', [[mid]], co)
    t_cancel = time.time()
    log(acc, pgf, mid, mv['name'], 'cancelled', 'state=' + rpc('read', [[mid], ['state']], co)[0]['state'])
    return finish(acc, mid, mv['name'], line, t_cancel) and ok


def finish(acc, mid, name, line, t_cancel):
    co, pgf = CO[acc], PGF[acc][1]
    assert rpc('read', [[mid], ['state']], co)[0]['state'] == 'cancel', 'not cancelled'

    ok2, info2, secs2 = wait_sheets(line, 'Not posted', 0.0, pgf)
    log(acc, pgf, mid, name, 'verify cancelled', f"{'PASS' if ok2 else 'FAIL'} after {secs2}s funds_available={info2 if ok2 else ''} {'' if ok2 else info2}")
    if not ok2:
        return False                                  # keep it cancelled, stop for review
    time.sleep(max(0, 240 - (time.time() - t_cancel)))  # Odoo 19 mirror: 2-min poll applies the cancel to its copy
    try:
        rpc('unlink', [[mid]], co)
        gone = rpc('search_count', [[('id', '=', mid)]], co) == 0
        log(acc, pgf, mid, name, 'deleted', 'gone' if gone else 'STILL EXISTS')
    except xmlrpc.client.Fault as e:
        log(acc, pgf, mid, name, 'delete refused', 'left cancelled: ' + e.faultString.strip().splitlines()[-1][:200])
    return ok2


if __name__ == '__main__':
    if sys.argv[1:2] == ['--resume']:                # finish a test entry this script already cancelled
        mid = int(sys.argv[2]); mine.add(mid)
        l = M.execute_kw(db, uid, key, 'account.move.line', 'search_read', [[('move_id', '=', mid), ('account_id', 'in', list(CO))]],
                         {'fields': ['id', 'account_id', 'move_id'], 'context': {'allowed_company_ids': list(set(CO.values()))}})[0]
        assert M.execute_kw(db, uid, key, 'account.move', 'read', [[mid], ['ref']], {'context': {'allowed_company_ids': list(set(CO.values()))}})[0]['ref'] == REF
        sys.exit(0 if finish(l['account_id'][0], mid, l['move_id'][1], l['id'], 0) else 1)
    for a in [int(x) for x in sys.argv[1:]] or list(OPS):
        if not run(a):
            print('STOP: verification failed on', OPS[a]); break
