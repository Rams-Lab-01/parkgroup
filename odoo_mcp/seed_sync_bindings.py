"""Seed the PGRE sync binding table on the VPS from the existing migration maps.

The sgc_pgre_sync engine needs (model, pgre_id, vps_id) bindings for everything
the October 2026 bulk migration already created. Those pairs live in the
machine-readable maps produced by build_id_mapping.py / import_moves.py:

  - import_map_sgc_mt_parkgroup.json   {"maps": {"invoices": {old: new, ...}, ...}}
  - import_map_prod_je.json            (journal entries)
  - import_map_prod_pay.json           (payments)
  - target_mapping_2026-10-06.json     (companies, journals, accounts, partners)

This script pushes them into pgre.sync.binding / pgre.sync.cursor over the
normal Odoo external API (same transport as the migration itself).

Dry-run by default: prints per-model would-create / already-present counts.
``--apply`` writes. Refuses --apply unless the db name contains 'parkgroup'
or --force is passed.

Usage (from C:\\Parkgroup Data\\odoo_mcp):
  python seed_sync_bindings.py                # dry-run
  python seed_sync_bindings.py --apply        # write bindings
  python seed_sync_bindings.py --apply --start-write-date "2026-10-06 00:00:00"
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))
from sgc_target_read import connect, rpc  # noqa: E402

# dataset name (import maps) -> VPS model
DATASET_MODELS = {
    "invoices": "account.move",
    "bills": "account.move",
    "journal_entries": "account.move",
    "customer_refunds": "account.move",
    "vendor_refunds": "account.move",
    "receipts": "account.move",
    "payments": "account.payment",
}

# entity name (target mapping) -> VPS model
ENTITY_MODELS = {
    "partners": "res.partner",
    "accounts": "account.account",
    "journals": "account.journal",
    "companies": "res.company",
    "currencies": "res.currency",
    "taxes": "account.tax",
    "products": "product.product",
}

BINDING_MODEL = "pgre.sync.binding"
CURSOR_MODEL = "pgre.sync.cursor"
BATCH = 500


def load_maps():
    """Merge every map file into {model: {pgre_id: vps_id}}."""
    out = {}

    def _add(model, old, new):
        if not old or not new:
            return
        out.setdefault(model, {})
        out[model][str(old)] = str(new)

    for name in ("import_map_sgc_mt_parkgroup.json", "import_map_prod_je.json",
                 "import_map_prod_pay.json"):
        path = ROOT / name
        if not path.exists():
            print(f"  (skip missing {name})")
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        for dataset, mapping in (data.get("maps") or {}).items():
            model = DATASET_MODELS.get(dataset)
            if not model:
                print(f"  (unknown dataset {dataset!r} in {name} - skipped)")
                continue
            for old, new in mapping.items():
                _add(model, old, new)
            print(f"  {name}: dataset {dataset} -> {model}: {len(mapping)} pair(s)")

    target = ROOT / "target_mapping_2026-10-06.json"
    if target.exists():
        data = json.loads(target.read_text(encoding="utf-8"))
        # accept either {"entities": {...}} or a flat {entity: {old: new}}
        entities = data.get("entities", data) if isinstance(data, dict) else {}
        if isinstance(entities, dict):
            for entity, mapping in entities.items():
                model = ENTITY_MODELS.get(entity)
                if not model or not isinstance(mapping, dict):
                    continue
                for old, new in mapping.items():
                    if isinstance(new, dict):
                        new = new.get('new_id')
                    if new is None:
                        continue
                    _add(model, old, new)
                print(f"  target_mapping: entity {entity} -> {model}: "
                      f"{len(mapping)} pair(s)")
    else:
        print("  (target_mapping_2026-10-06.json missing - reference data not seeded)")
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true",
                        help="write the bindings (default: dry-run)")
    parser.add_argument("--force", action="store_true",
                        help="allow --apply on any db name")
    parser.add_argument("--start-write-date", default="2026-10-06 00:00:00",
                        help="initial cursor write_date (only set when absent)")
    args = parser.parse_args()

    creds, uid, rid = connect()
    db = creds["ODOO_DB"]

    def kw(model, method, call_args, kwargs=None):
        return rpc(creds["ODOO_URL"], "object", "execute_kw",
                   [db, uid, creds["ODOO_API_KEY"], model, method, call_args,
                    kwargs or {}], rid)

    print(f"db={db} url={creds['ODOO_URL']} uid={uid}")
    maps = load_maps()

    totals = {}
    for model, mapping in sorted(maps.items()):
        pairs = [(int(old), int(new)) for old, new in mapping.items()]
        old_ids = [old for old, _ in pairs]
        existing_rows = kw(BINDING_MODEL, "search_read", [], {
            "domain": [["model", "=", model], ["pgre_id", "in", old_ids]],
            "fields": ["pgre_id"], "limit": 0}) or []
        present = {row["pgre_id"] for row in existing_rows}
        to_create = [old for old, _ in pairs if old not in present]
        totals[model] = (len(pairs), len(present), len(to_create))
        print(f"{model}: {len(pairs)} pair(s), {len(present)} already bound, "
              f"{len(to_create)} to create")
        if not to_create:
            continue
        if not args.apply:
            continue
        if "parkgroup" not in db and not args.force:
            raise SystemExit(f"refusing --apply on db {db!r} without --force")
        new_by_old = dict(pairs)
        batch = []
        created = 0
        for old in to_create:
            batch.append({"model": model, "pgre_id": old,
                          "vps_id": new_by_old[old], "state": "synced"})
            if len(batch) >= BATCH:
                kw(BINDING_MODEL, "create", [batch])
                created += len(batch)
                batch = []
        if batch:
            kw(BINDING_MODEL, "create", [batch])
            created += len(batch)
        print(f"  created {created} binding(s)")

    if args.apply:
        cursor = kw(CURSOR_MODEL, "search_read", [], {
            "domain": [], "fields": ["id"], "limit": 1}) or []
        if not cursor:
            kw(CURSOR_MODEL, "create", [[
                {"model": "account.move",
                 "last_write_date": args.start_write_date},
                {"model": "account.payment",
                 "last_write_date": args.start_write_date},
            ]])
            print(f"cursors initialized at {args.start_write_date}")
        else:
            print("cursors already exist - left untouched")
    else:
        print("dry-run: nothing written. Re-run with --apply to write.")

    print("summary:", json.dumps(
        {m: {"pairs": p, "existing": e, "to_create": t}
         for m, (p, e, t) in totals.items()}, indent=2))


if __name__ == "__main__":
    main()