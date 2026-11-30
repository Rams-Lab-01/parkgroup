"""Check the cash rule (owner 19-Nov-2026) on the 132 cash entries adjusted that day:
receipts need nothing; payments need nothing if every cash line is on a cash book or a file is attached,
otherwise the signed voucher is asked for."""
import json, glob, collections
from proof import requirement, proof, d
M = {m['id']: m for m in d['moves']}
adj = json.load(open(sorted(glob.glob('../evidence/adjust_apply_*.json'))[-1]))
c = collections.Counter()
for x in adj:
    legs = proof(M[x['id']]); need = requirement(M[x['id']], legs, x['attachments'])
    if x['side'] == 'receipt': assert need is None, x
    elif x['attachments'] or all(g['stmt'] for g in legs): assert need is None, x
    else: assert need and 'voucher signed by the recipient' in need, x
    c[(x['side'], 'voucher needed' if need else 'nothing needed', 'on cash book' if all(g['stmt'] for g in legs) else '')] += 1
print('ok', dict(c))
