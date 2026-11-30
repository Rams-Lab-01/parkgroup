"""Clone (after R4) vs the PGRE FUNDS sheet: Odoo live = sheet PGRE live (col I), so Odoo + open ITEMS = reported (col H)."""
import csv, re, sys
norm = lambda s: re.sub(r'[^a-z0-9]', '', (s or '').lower())
W = sys.argv[1] if len(sys.argv) > 1 else 'work4'
# sheet 'PG FUNDS vs PGRE' read 27 Nov: account id -> (open items G, reported H or None, PGRE live I)
SHEET = {'4641': (-2.10, -42061.19, -42059.09), '4642': (0, 1657.50, 1657.50), '4650': (-21116.38, 30561043.93, 30582160.31),
 '4651': (145116.96, 1734437.89, 1589320.93), '885': (0, None, -160000.00), '4639': (0, None, 0), '6531': (49999.67, 470461.59, 420461.92),
 '4638': (0, 0, 0), '4259': (0, 54703.78, 54703.78), '4260': (-33749.13, 29283512.96, 29317262.09), '4261': (34466.31, 1541522.00, 1507055.69),
 '381': (0, None, 11113.00), '4273': (-0.43, 423717.19, 423717.62), '4314': (0, None, 7421040.16), '2645': (0, None, 21760.55),
 '6510': (0, 166114.87, 166114.87), '6513': (0.20, 6367785.50, 6367785.30), '6753': (-10.26, 67987.96, 67998.22), '1221': (0, None, -132000.00),
 '2647': (0, None, -1217.03), '6515': (-0.67, 29759.90, 29760.57), '1330': (0, 0, 0), '6504': (0, 184.90, 184.90), '213': (0, None, 0),
 '1324': (0, None, 230732.48), '5050': (0, 0, 0), '717': (-551105.05, 370588.89, 921693.94), '5051': (0, None, -94527.00),
 '5052': (103298.90, 361099.20, 257800.30), '6492': (0, None, 0), '5056': (-141245.18, 4236.82, 145482.00), '5092': (0, None, 0),
 '6777': (0, None, -2246534.00), '2165': (0, 0, 0), '2375': (155000.00, 294435.16, 139435.16), '2206': (27585.00, -438510.00, -466095.00),
 '2161': (0, None, 0), '6485': (0, 0, 0), '6486': (0, None, 0), '2241': (0, None, 23698.20), '1053': (0, None, 0)}
F = list(csv.DictReader(open('evidence/funds_compare_20261127.csv', encoding='utf-8')))
G = {(r['company'], norm(r['account'])): r for r in csv.DictReader(open(f'{W}/r4_groups.csv', encoding='utf-8')) if r['when'] == 'live'}
out, agree = [], 0
for f in F:
    g = G.get((f['company'], norm(f['name_pgre'])))
    items, rep, pg_sheet = SHEET[f['pgre_account']]
    odoo = float(g['odoo']) if g else 0.0
    pg_fetch = float(g['pgre']) if g else 0.0
    ok = abs(odoo - pg_sheet) < 0.005
    agree += ok
    out.append(dict(account=f['pgre_account'], name=f['name_pgre'], company=f['company'], pgre_live_sheet=pg_sheet, pgre_at_fetch=round(pg_fetch, 2),
                    odoo_clone=round(odoo, 2), odoo_minus_pgre=round(odoo - pg_sheet, 2), open_items=items,
                    reported=rep if rep is not None else '', odoo_plus_items=round(odoo + items, 2) if rep is not None else '',
                    status='AGREES' if ok else 'DIFF'))
w = csv.DictWriter(open('evidence/r4_sheet_check_20261127.csv', 'w', newline='', encoding='utf-8'), fieldnames=list(out[0]))
w.writeheader(); w.writerows(out)
for r in out:
    if r['status'] != 'AGREES' or r['pgre_at_fetch'] != r['pgre_live_sheet']:
        print(r)
print('Odoo clone = sheet PGRE live:', agree, 'of', len(out))
