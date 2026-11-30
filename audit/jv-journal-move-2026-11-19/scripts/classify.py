import json, collections, re
import os; d = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "evidence", "pgre_jv_dump_19nov.json")))
A = {a['id']: a for a in d['accs']}
IC = re.compile(r'^(AIWA|Alif Investment|IC3|PBR1|PBR2|PGD|PGI|PGS|PH) Payable$', re.I)
def kind(aid):
    a = A[aid]; n = a['name'].strip()
    if IC.match(n): return 'ic'
    if a['account_type'] in ('asset_cash','liability_credit_card'):
        if re.search(r'cash|petty', n, re.I): return 'cash'
        if re.search(r'alaan|amex|credit card', n, re.I): return 'card'
        return 'bank'
    if 'Current Account' in n and a['account_type']=='equity': return 'owner'
    return 'other'
L = collections.defaultdict(list)
for l in d['lines']: L[l['move_id'][0]].append(l)
def classify(m):
    ls = L[m['id']]; K = collections.defaultdict(lambda: [0.0, 0.0]); accs = collections.defaultdict(set)
    for l in ls:
        k = kind(l['account_id'][0]); K[k][0] += l['debit']; K[k][1] += l['credit']; accs[k].add(l['account_id'][0])
    money = [k for k in ('bank','cash','card') if k in K]
    nmoney = sum(len(accs[k]) for k in money)
    if not money:
        if 'ic' in K: return 'C1 Intercompany adjustment (no bank/cash)'
        if 'owner' in K: return 'C2 Owner current-account adjustment (no bank/cash)'
        return 'C3 Accrual / reclass / other (no bank/cash)'
    if nmoney >= 2 and set(K) <= {'bank','cash','card'}: return 'B5 Transfer between own bank/cash accounts'
    if nmoney >= 2: return 'B6 Several bank/cash accounts + other lines (split needed)'
    k = money[0]; dr, cr = K[k]
    if dr and cr: return 'B7 One bank/cash account, money in AND out (lump, split needed)'
    side = 'receipt' if dr else 'payment'
    if 'ic' in K: return f'B3 {k} {side} with intercompany'
    if 'owner' in K: return f'B4 {k} {side} with owner current account'
    return f'B1 {k} {side}' if side=='payment' else f'B2 {k} {side}'
if __name__ == '__main__':
    comp = collections.Counter(); amt = collections.defaultdict(float); rec = collections.Counter()
    for m in d['moves']:
        c = classify(m); comp[c] += 1
        amt[c] += sum(l['debit'] for l in L[m['id']])
        if any(l['matching_number'] for l in L[m['id']]): rec[c] += 1
    for c in sorted(comp): print(f"{comp[c]:5d}  rec {rec[c]:4d}  AED {amt[c]:>16,.2f}  {c}")
    print(sum(comp.values()))
