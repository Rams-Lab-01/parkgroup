"""Re-apply chosen PGRE records through the sync's own applier (same mapping, twin adoption and bindings as the poller).

For PGRE entries Odoo lacks or holds with other amounts/dates. Reads REPLAY (json {"moves": [...], "pays": [...]} of
PGRE ids); skips the owner's hold lists and customer invoices (poll_domain); never touches the poll cursor.
Run in `odoo shell` (reads PGRE, read-only there); rolls back unless COMMIT=1. Prints the applier's counts.
"""
import json
import os

from odoo.addons.sgc_pgre_sync.services import specs
from odoo.addons.sgc_pgre_sync.services.applier import PgreApplier
from odoo.addons.sgc_pgre_sync.services.pgre_remote import PgreRemote

ids = json.load(open(os.environ.get("REPLAY", "/tmp/replay_ids.json")))
remote = PgreRemote.from_env(env)  # noqa: F821
remote.authenticate()
applier = PgreApplier(env, remote, dry_run=False)  # noqa: F821
for model, key in (("account.move", "moves"), ("account.payment", "pays")):
    held = {int(i) for i in (env["ir.config_parameter"].sudo().get_param("pgre_sync.hold.%s" % model) or "").split(",") if i.strip().isdigit()}  # noqa: F821
    want = [i for i in ids[key] if i not in held]
    rows = list(remote.search_read(model, [("id", "in", want)] + specs.source_domain(model) + specs.poll_domain(model),
                              specs.source_fields(model), order=specs.source_order(model),
                              context=specs.source_context(model)))
    counts = applier.apply_records(model, rows)
    print(model, "asked", len(ids[key]), "held", len(ids[key]) - len(want), "read", len(rows), counts)
env.cr.flush()  # noqa: F821
if os.environ.get("COMMIT") == "1":
    env.cr.commit()  # noqa: F821
    print("COMMITTED")
else:
    env.cr.rollback()  # noqa: F821
    print("ROLLED BACK")
