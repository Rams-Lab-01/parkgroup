# -*- coding: utf-8 -*-
"""Wire fragmented sale-related accounting records to their sale contract.

Fee invoices (DLD / Admin / Oqood / Oqood OC) and legacy payment entries were
imported without the ``sold_id`` link, so the buyer / unit / project 360 view and
the collection dashboards saw them as orphans.

This migration reconnects them deterministically: a move whose partner is the
buyer of exactly ONE non-cancelled sale contract is linked to that contract.
``sold_id`` is the single source of truth - ``sold_property_id``, ``project_id``,
``property_id`` and ``property_unit_no`` are all derived from it, so we only ever
write ``sold_id`` and let the ORM recompute the rest.

Scope (deliberately narrow):
  * move_type in ('out_invoice', 'entry'), state = 'posted'
  * sold_id IS NULL (never overwrites an existing link)
  * partner is the buyer of EXACTLY one non-cancelled / non-refunded contract
    (ambiguous multi-contract buyers and non-buyer partners are left untouched)

Idempotent: re-running finds nothing to link.
"""
import logging
from collections import defaultdict

_logger = logging.getLogger(__name__)

MOVE_TYPES = ("out_invoice", "entry")


def migrate(cr, version):
    if not version:
        return
    from odoo import api, SUPERUSER_ID

    env = api.Environment(cr, SUPERUSER_ID, {})
    Contract = env["sale.contract"]
    Move = env["account.move"]

    contract_by_buyer = defaultdict(list)
    for contract in Contract.search([("state", "not in", ["cancelled", "refunded"])]):
        contract_by_buyer[contract.buyer_id.id].append(contract.id)

    def unique_contract(buyer_id):
        ids = contract_by_buyer.get(buyer_id or 0, [])
        return ids[0] if len(ids) == 1 else None

    total = 0
    for move_type in MOVE_TYPES:
        moves = Move.search([
            ("move_type", "=", move_type),
            ("state", "=", "posted"),
            ("sold_id", "=", False),
        ])
        by_contract = defaultdict(list)
        for move in moves:
            contract_id = unique_contract(move.partner_id.id)
            if contract_id:
                by_contract[contract_id].append(move.id)
        linked = 0
        for contract_id, move_ids in by_contract.items():
            Move.browse(move_ids).write({"sold_id": contract_id})
            linked += len(move_ids)
        total += linked
        _logger.info("19.0.2.97: linked %s %s(s) to sale contracts", linked, move_type)

    # Materialise the derived links for every freshly wired move.
    every = Move.search([
        ("move_type", "in", MOVE_TYPES),
        ("state", "=", "posted"),
        ("sold_id", "!=", False),
        ("property_id", "=", False),
    ])
    if every:
        every.modified(["sold_id"])
        every.flush_recordset(["property_id", "project_id", "property_unit_no"])

    _logger.info("19.0.2.97: total sale-related moves linked = %s", total)
