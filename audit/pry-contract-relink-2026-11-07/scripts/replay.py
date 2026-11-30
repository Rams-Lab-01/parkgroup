# Odoo shell: replay the PGRE moves the poller skipped after an error, through the live sync applier.
# PGRE is only READ (search_read). Commits only when REPLAY_COMMIT=1. Input: /tmp/relink/unbal_ids.txt
import os
from collections import Counter
from odoo.addons.sgc_pgre_sync.services import specs
from odoo.addons.sgc_pgre_sync.services.pgre_remote import PgreRemote
from odoo.addons.sgc_pgre_sync.services.applier import PgreApplier

COMMIT = os.environ.get("REPLAY_COMMIT") == "1"
ids = [int(x) for x in open("/tmp/relink/unbal_ids.txt").read().split()]
remote = PgreRemote.from_env(env)
remote.authenticate()
model = "account.move"
rows = list(remote.search_read(model, [("id", "in", ids)] + specs.source_domain(model), specs.source_fields(model),
                          order=specs.source_order(model), context=specs.source_context(model)))
print("fetched", len(rows), "of", len(ids))
Log = env["pgre.sync.log"]
first_log = Log.search([], order="id desc", limit=1).id
applier = PgreApplier(env, remote, dry_run=False)
res = Counter()
for r in rows:
    out = applier.apply_records(model, [r])
    res.update({k: v for k, v in out.items() if v})
print("result", dict(res))
logs = Log.search([("id", ">", first_log), ("model", "=", model)])
print(Counter(l.action for l in logs))
for l in logs.filtered(lambda l: l.action == "error")[:8]:
    print("  ERR", l.pgre_id, (l.summary or "")[:90], str(l.payload)[:200])
moves = env["account.move"].browse([b.vps_id for b in env["pgre.sync.binding"].search([("model", "=", model), ("pgre_id", "in", ids)])]).exists()
print("bound moves now", len(moves), Counter((m.move_type, m.state) for m in moves))
import json
pga = json.load(open("/tmp/relink/pg_amounts.json"))
B = env["pgre.sync.binding"]
bad = []
for m in moves:
    pg = B.search([("model", "=", model), ("vps_id", "=", m.id)], limit=1).pgre_id
    if m.move_type != "entry" and abs(m.amount_total - pga[str(pg)][0]) > 0.005:
        bad.append((m.name, m.amount_total, pga[str(pg)]))
print("amount mismatches vs PGRE:", len(bad), bad[:10])
if COMMIT:
    env.cr.commit(); print("COMMITTED")
else:
    env.cr.rollback(); print("ROLLED BACK")
