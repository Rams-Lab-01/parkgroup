"""Compare PGD Funds LEDGER with the PG Funds-account lines of PGRE FUNDS LEDGER, by Line ID. Read-only.
usage (VPS): python3 ledger_compare.py <PGRE FUNDS id> <PGD Funds id>"""
import json, subprocess, sys, urllib.request, urllib.parse
from collections import Counter
from pgd_ledger import PGF
subprocess.run(['rclone', 'about', 'gdrive:'], capture_output=True)
tok = json.loads(json.loads(subprocess.run(['rclone', 'config', 'dump'], capture_output=True, text=True).stdout)['gdrive']['token'])['access_token']

def get(sid, rng):
    u = f'https://sheets.googleapis.com/v4/spreadsheets/{sid}/values/{urllib.parse.quote(rng)}?valueRenderOption=UNFORMATTED_VALUE'
    v = json.load(urllib.request.urlopen(urllib.request.Request(u, headers={'Authorization': 'Bearer ' + tok}), timeout=300)).get('values', [])
    h = {k: i for i, k in enumerate(v[0])}
    return h, v[1:]

hA, A = get(sys.argv[1], 'LEDGER!A:Z')
hB, B = get(sys.argv[2], 'LEDGER!A:N')
cell = lambda r, h, k: r[h[k]] if h[k] < len(r) else ''
a = {}
for r in A:
    lid, acc = cell(r, hA, 'Line ID'), cell(r, hA, 'Account ID')
    if lid != '' and acc != '' and int(acc) in PGF:
        a.setdefault(int(lid), []).append(r)
b = {}
for r in B:
    lid = cell(r, hB, 'Line ID')
    if lid != '':
        b.setdefault(int(lid), []).append(r)
print('PGRE FUNDS rows on PG Funds accounts', sum(map(len, a.values())), 'ids', len(a), '| PGD Funds rows', sum(map(len, b.values())), 'ids', len(b))
print('dup ids PGRE FUNDS', sum(1 for v in a.values() if len(v) > 1), '| dup ids PGD', sum(1 for v in b.values() if len(v) > 1))
onlyA, onlyB = sorted(set(a) - set(b)), sorted(set(b) - set(a))
print('only in PGRE FUNDS', len(onlyA), '| only in PGD', len(onlyB))
diff = [i for i in set(a) & set(b) if round(float(cell(a[i][0], hA, 'Balance') or 0) - float(cell(b[i][0], hB, 'Net') or 0), 2)]
print('net differs', len(diff))
net = lambda rs, h, k: round(sum(float(cell(r, h, k) or 0) for v in rs for r in v[:1]), 2)
print('net PGRE FUNDS', net(a.values(), hA, 'Balance'), '| net PGD', net(b.values(), hB, 'Net'))
for tag, ids, rows, h, k in (('onlyA', onlyA, a, hA, 'Synced At'), ('onlyB', onlyB, b, hB, 'Synced At')):
    print(tag, 'by synced-at day', Counter(str(cell(rows[i][0], h, k))[:10] for i in ids).most_common(8))
    print(tag, 'sample', [(i, cell(rows[i][0], h, 'Date')) for i in ids[-5:]])
print('newest synced PGRE FUNDS', max(str(cell(r, hA, 'Synced At')) for v in a.values() for r in v), '| PGD', max(str(cell(r, hB, 'Synced At')) for v in b.values() for r in v))
