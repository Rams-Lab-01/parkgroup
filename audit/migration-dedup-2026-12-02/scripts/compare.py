"""Compare two month_close_check.py CSVs (before/after): differing cells, total abs diff, and every cell that got worse."""
import csv, sys
def load(p):
    return {(r["company"], r["month"], r["account"]): (float(r["diff"]), r["core"] == "True") for r in csv.DictReader(open(p))}
B, A = load(sys.argv[1]), load(sys.argv[2])
for name, flt in (("all accounts", lambda c: True), ("core (excl AR/revenue)", lambda c: c)):
    kb, ka = [k for k in B if flt(B[k][1])], [k for k in A if flt(A[k][1])]
    print("%-24s diff cells %5d -> %5d | abs diff %16.2f -> %16.2f" % (name, len(kb), len(ka), sum(abs(B[k][0]) for k in kb), sum(abs(A[k][0]) for k in ka)))
worse = [(k, B.get(k, (0, 0))[0], A.get(k, (0, 0))[0]) for k in set(B) | set(A) if abs(A.get(k, (0, 0))[0]) > abs(B.get(k, (0, 0))[0]) + 0.005]
print("cells that got WORSE:", len(worse))
for k, b, a in sorted(worse, key=lambda x: -(abs(x[2]) - abs(x[1])))[:20]:
    print("  ", k[0][:24], k[1], k[2][:32], round(b, 2), "->", round(a, 2))
