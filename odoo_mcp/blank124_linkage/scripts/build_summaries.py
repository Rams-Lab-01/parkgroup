import csv, io, os, sys
from collections import defaultdict

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
LOCAL = r"C:\Parkgroup Data\reports\payment_attribution_2026-10-22"

manual = list(csv.DictReader(open(os.path.join(LOCAL, "payment_attribution_bd_manual_detail.csv"), encoding="utf-8")))
allr = list(csv.DictReader(open(os.path.join(LOCAL, "payment_attribution_bd_all_detail.csv"), encoding="utf-8")))


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


# ---- manual summary: project / unit / customer / total ----
rows = []
for key, label, extra in [
    (lambda r: r["project"], "project", ""),
    (lambda r: "%s / %s" % (r["project"], r["unit_number"]), "unit", ""),
    (lambda r: r["customer"], "customer", None),
]:
    agg = defaultdict(lambda: [0, 0.0, 0, ""])
    for r in manual:
        k = key(r)
        a = agg[k]
        a[0] += 1
        a[1] += num(r["amount"])
        a[2] += 1 if r["stale_candidate"].startswith("YES") else 0
        if extra is None:
            a[3] = r["project"]
    for k, v in agg.items():
        rows.append([label, k, v[0], "%.2f" % v[1], v[2], v[3]])
tot = [0, 0.0, 0]
for r in manual:
    tot[0] += 1
    tot[1] += num(r["amount"])
    tot[2] += 1 if r["stale_candidate"].startswith("YES") else 0
rows.append(["total", "all manually linked payments", tot[0], "%.2f" % tot[1], tot[2], ""])
rows.sort(key=lambda x: (x[0], -num(x[3])))

with open(os.path.join(LOCAL, "payment_attribution_bd_manual_summary.csv"), "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(["level", "key", "payments", "total_amount", "stale_candidates", "detail"])
    w.writerows(rows)

# ---- all summary: project / project x source / total / total by source ----
rows = []
def add(label, key, sel):
    agg = defaultdict(lambda: [0, 0.0, 0, 0, 0])
    for r in allr:
        k = key(r)
        if not sel(r):
            continue
        a = agg[k]
        a[0] += 1
        a[1] += num(r["amount"])
        a[2] += 1 if r["source"] == "manual link" else 0
        a[3] += 1 if r["stale_candidate"].startswith("YES") else 0
        a[4] += 1 if r["stability"].startswith("stored only") else 0
    for k, v in agg.items():
        rows.append([label, k, v[0], "%.2f" % v[1], v[2], v[3], v[4]])

add("project", lambda r: r["project"], lambda r: True)
add("project x source", lambda r: "%s / %s" % (r["project"], "manual link" if r["source"] == "manual link" else "derived"),
    lambda r: True)
add("total", lambda r: "all attributed payments", lambda r: True)
add("total by source", lambda r: "manual link" if r["source"] == "manual link" else "derived", lambda r: True)
rows.sort(key=lambda x: (x[0], -num(x[3])))

with open(os.path.join(LOCAL, "payment_attribution_bd_all_summary.csv"), "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(["level", "key", "payments", "total_amount", "manually_pinned", "stale_candidates", "derived_that_would_not_survive"])
    w.writerows(rows)

print("manual summary rows:", len(rows))
print("manual set: %d payments, stale %d" % (tot[0], tot[2]))
stale = [r for r in allr if r["stale_candidate"].startswith("YES")]
unprot = [r for r in allr if r["stability"].startswith("stored only")]
print("all attributed: %d | stale %d | derived-without-live-source %d" % (len(allr), len(stale), len(unprot)))
print()
print("--- all summary ---")
for r in rows:
    print("  " + " | ".join(str(x) for x in r))
