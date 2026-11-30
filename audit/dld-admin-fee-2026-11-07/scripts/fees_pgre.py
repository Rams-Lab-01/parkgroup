"""Read-only: how PGRE carries DLD / Admin / Oqood / other fees on confirmed sale contracts."""
import datetime as dt, json, re
from collections import Counter, defaultdict
from pgre_env import c
cons = list(c.iter_search_read("property.contract", [("state", "=", "confirmed")], ["name", "property_id", "company_id", "loan_line_ids", "date"]))
lines = list(c.iter_search_read("loan.line", [("id", "in", [i for k in cons for i in k["loan_line_ids"]])], ["name", "date", "amount", "percentage", "invoice_id"]))
L = {l["id"]: l for l in lines}
FEE = re.compile(r"dld|admin|oqood|registration|rak|title|fee|charge", re.I)
kind = lambda n: ("DLD" if re.search("dld", n, re.I) else "ADMIN" if re.search("admin", n, re.I) else "OQOOD" if re.search("oqood", n, re.I)
                  else "RAK" if re.search(r"\brak\b", n, re.I) else "OTHER FEE")
stat = defaultdict(list); names = Counter(); nofee = 0; samples = []
for k in cons:
    ls = sorted([L[i] for i in k["loan_line_ids"] if i in L], key=lambda l: (l["date"] or "", l["id"]))
    inst = [l for l in ls if not FEE.search(l["name"] or "")]
    fees = [l for l in ls if FEE.search(l["name"] or "")]
    if not fees: nofee += 1; continue
    price = sum(l["amount"] for l in inst) or 1
    first = inst[0] if inst else None
    # booking = first installment; "booking complete" proxy = date the cumulative installments reach the first installment amount
    for f in fees:
        names[f["name"]] += 1
        off = (dt.date.fromisoformat(f["date"]) - dt.date.fromisoformat(first["date"])).days if first and f["date"] and first["date"] else None
        stat[kind(f["name"])].append((round(f["amount"] / price * 100, 2), f["amount"], off, bool(f["invoice_id"]), k["company_id"][1][:22]))
    if len(samples) < 4: samples.append((k["name"], [(l["name"], l["date"], l["amount"]) for l in ls[:6]]))
print("confirmed contracts", len(cons), "| without any fee line", nofee)
print("fee line names", names.most_common(12))
for kd, v in stat.items():
    offs = [x[2] for x in v if x[2] is not None]
    print(f"\n{kd}: {len(v)} lines | invoiced {sum(x[3] for x in v)}")
    print("  % of price (top):", Counter(x[0] for x in v).most_common(5))
    print("  amount (top):", Counter(x[1] for x in v).most_common(5))
    print("  days after 1st installment (top):", Counter(offs).most_common(8))
    print("  by company:", Counter(x[4] for x in v).most_common(5))
for s in samples: print(s)
