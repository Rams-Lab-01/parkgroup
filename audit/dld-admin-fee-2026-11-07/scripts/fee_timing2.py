"""Read-only PGRE. installment.template fields + usage, and fee due vs booking (Installment 1) fully-paid date."""
from collections import Counter
from datetime import date
from pgre_env import c
tf = c.fields_get("installment.template", ["string", "type", "relation"])
print("template fields", {k: (v["string"], v["type"]) for k, v in tf.items() if not k.startswith(("message", "activity", "website", "create", "write", "__"))})
tmpl = list(c.iter_search_read("installment.template", [], ["name"]))
cons = list(c.iter_search_read("property.contract", [("state", "=", "confirmed")], ["name", "template_id", "company_id", "loan_line_ids"]))
use = Counter(k["template_id"][1] if k["template_id"] else None for k in cons)
print("templates", len(tmpl), "used by confirmed contracts:", use.most_common(12))
lines = {l["id"]: l for l in c.iter_search_read("loan.line", [("id", "in", [i for k in cons for i in k["loan_line_ids"]])], ["name", "date", "amount", "invoice_id"])}
inst1 = {}
for k in cons:
    ls = [lines[i] for i in k["loan_line_ids"] if i in lines]
    i1 = next((l for l in ls if l["name"] == "Installment 1" and l["invoice_id"]), None)
    fees = [l for l in ls if l["name"] in ("Admin Fee", "DLD", "Oqood Charges", "Registration Fee") and l["date"]]
    if i1 and fees:
        inst1[k["name"]] = (i1["invoice_id"][0], min(f["date"] for f in fees), k["company_id"][1][:12], k["template_id"][1] if k["template_id"] else "-")
# when did Installment 1 become fully paid: latest partial on its receivable line, if the invoice is paid
inv = {m["id"]: m for m in c.read("account.move", list({v[0] for v in inst1.values()}), ["payment_state", "line_ids"])}
rl = {l["move_id"][0]: l["id"] for l in c.iter_search_read("account.move.line", [("move_id", "in", list(inv)), ("account_id.account_type", "=", "asset_receivable")], ["move_id"])}
last = {}
for p in c.iter_search_read("account.partial.reconcile", [("debit_move_id", "in", list(rl.values()))], ["debit_move_id", "max_date"]):
    d = p["debit_move_id"][0]
    last[d] = max(last.get(d, ""), p["max_date"])
gap = Counter()
rows = []
for name, (iid, fee_date, co, t) in inst1.items():
    if inv[iid]["payment_state"] not in ("paid", "in_payment"):
        gap["booking not fully paid"] += 1; continue
    paid_on = last.get(rl.get(iid))
    if not paid_on:
        gap["no partial"] += 1; continue
    d = (date.fromisoformat(fee_date) - date.fromisoformat(paid_on)).days
    b = "fee before booking paid" if d < 0 else "0-7d" if d <= 7 else "8-35d" if d <= 35 else ">35d"
    gap[(co, b)] += 1
    rows.append((name, co, t, paid_on, fee_date, d))
print("fee due vs booking fully paid:", sorted(gap.items(), key=str))
for r in rows[:12]: print("  ", r)
