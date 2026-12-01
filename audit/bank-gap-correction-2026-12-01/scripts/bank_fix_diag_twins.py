"""Read-only: for each MISSING PGRE entry, the migrated Odoo entry the applier takes as its twin, and where that
twin's bank lines sit compared with PGRE's."""
import csv
import glob
from collections import Counter

from odoo.addons.sgc_pgre_sync.services.applier import PgreApplier
from odoo.addons.sgc_pgre_sync.services.pgre_remote import PgreRemote

su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids})  # noqa: F821
remote = PgreRemote.from_env(su)
remote.authenticate()
ap = PgreApplier(su, remote, dry_run=True)
out = csv.writer(open("/tmp/bank_fix_twins.csv", "w", newline=""))
out.writerow(["journal", "pgre_move", "pgre_name", "date", "pgre_bank_lines", "twin_id", "twin_name", "twin_bank_lines", "twin_total", "pgre_total", "verdict"])
summary = Counter()
for path in sorted(glob.glob("/tmp/bank_trace_[0-9]*.csv")):
    jid = path[-7:-4]
    keys = sorted({r["pgre_key"] for r in csv.DictReader(open(path)) if r["class"] == "MISSING" and r["pgre_key"].startswith("account.move:")})
    if not keys:
        continue
    for m in remote.read("account.move", [int(k.split(":")[1]) for k in keys], ["name", "date", "company_id", "line_ids", "amount_total"]):
        pl = remote.read("account.move.line", m["line_ids"], ["account_id", "balance", "account_type"])
        pbank = sorted("%s %.2f" % (l["account_id"][1].split(" ")[0], l["balance"]) for l in pl if l["account_type"] == "asset_cash")
        company = ap.resolve_company(m["company_id"])
        twin = ap.find_migrated_twin(m["name"], company.id, ("entry",), date=m["date"])
        if not twin:
            verdict = "no twin: applier creates it"
            tb, ttot = [], ""
        else:
            tb = sorted("%s %.2f" % (l.account_id.with_company(twin.company_id).code, l.balance) for l in twin.line_ids if l.account_id.account_type == "asset_cash")
            ttot = "%.2f" % twin.amount_total
            same_amounts = sorted(x.split(" ")[1] for x in tb) == sorted(x.split(" ")[1] for x in pbank)
            verdict = "twin same amounts, other bank account" if same_amounts and tb else ("twin has no bank line" if not tb else "twin differs")
        summary[(jid, verdict)] += 1
        out.writerow([jid, m["id"], m["name"], m["date"], "; ".join(pbank), twin.id or "", twin.name or "", "; ".join(tb), ttot, "%.2f" % m["amount_total"], verdict])
for k, v in sorted(summary.items()):
    print(k, v)
su.cr.rollback()
