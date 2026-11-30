"""Per company and normalised account name: PGRE GL vs Odoo 19 (all same-name accounts summed) vs sheet reported.
Inputs: evidence/funds_compare_20261127.csv (PGRE side per account) + evidence/sgc_cash_by_name_20261127.txt."""
import csv, re, collections
norm = lambda s: re.sub(r'[^a-z0-9]', '', (s or '').lower())
P = list(csv.DictReader(open('evidence/funds_compare_20261127.csv', encoding='utf-8')))
S = collections.defaultdict(lambda: [0.0, 0.0, []])
for line in open('evidence/sgc_cash_by_name_20261127.txt', encoding='utf-8'):
    p = line.rstrip('\n').split('|')
    if len(p) < 8 or not p[0].isdigit(): continue
    k = (p[0], norm(p[2])); S[k][0] += float(p[6]); S[k][1] += float(p[7]); S[k][2].append(p[1])
f = lambda x: float(x) if x not in ('', 'None') else None
out = []
for r in P:
    k = (r['company'], norm(r['name_pgre']))
    s = S.get(k, [0.0, 0.0, []])
    pc, pl, rep = f(r['pgre_cut']), f(r['pgre_live']), f(r['sheet_reported'])
    out.append(dict(pgre_account=r['pgre_account'], name=r['name_pgre'], company=r['company'], sgc_accounts='+'.join(s[2]),
                    pgre_cut=pc, sgc_cut=round(s[0], 2), diff_cut=round(s[0] - pc, 2),
                    pgre_live=pl, sgc_live=round(s[1], 2), diff_live=round(s[1] - pl, 2),
                    sheet_reported=rep, sgc_minus_reported=None if rep is None else round(s[1] - rep, 2)))
with open('evidence/funds_compare_by_name_20261127.csv', 'w', newline='', encoding='utf-8') as fh:
    w = csv.DictWriter(fh, fieldnames=list(out[0])); w.writeheader(); w.writerows(out)
print(f"{'acct':>5} {'name':30} co {'sgc accts':14} {'diff@31Oct':>13} {'diff live':>13} {'sgc-sheetH':>13}")
for o in out:
    if abs(o['diff_cut']) > 0.005 or abs(o['diff_live']) > 0.005:
        print(f"{o['pgre_account']:>5} {o['name'][:30]:30} {o['company']:>2} {o['sgc_accounts'][:14]:14} {o['diff_cut']:>13,.2f} {o['diff_live']:>13,.2f} {'' if o['sgc_minus_reported'] is None else format(o['sgc_minus_reported'], ',.2f'):>13}")
ok = sum(1 for o in out if abs(o['diff_cut']) <= 0.005)
print('accounts agreeing at 31 Oct:', ok, 'of', len(out), '| live:', sum(1 for o in out if abs(o['diff_live']) <= 0.005))
for k in ('pgre_cut', 'sgc_cut', 'pgre_live', 'sgc_live'):
    print(k, round(sum(o[k] for o in out), 2))
