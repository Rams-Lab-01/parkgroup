# -*- coding: utf-8 -*-
"""Second-pass wiring for sale invoices whose partner is not the contract buyer.

Some sale invoices were raised to a partner other than the contract's buyer_id
(co-buyer, sponsor, agent). They already carry a ``property_id`` hint (unit) but
no ``sold_id``. When that unit has exactly ONE non-cancelled sale contract the
invoice unambiguously belongs to it, so link it.

Guards:
  * never touches rental invoices (``tenancy_id`` must be empty)
  * only fills a NULL ``sold_id`` (never overwrites)
  * requires exactly one non-cancelled / non-refunded contract on the unit

Idempotent.
"""
import logging

_logger = logging.getLogger(__name__)

MOVE_TYPES = ("out_invoice", "entry")


def migrate(cr, version):
    if not version:
        return
    from odoo import api, SUPERUSER_ID

    env = api.Environment(cr, SUPERUSER_ID, {})
    Contract = env["sale.contract"]
    Move = env["account.move"]

    linked = 0
    for move_type in MOVE_TYPES:
        moves = Move.search([
            ("move_type", "=", move_type),
            ("state", "=", "posted"),
            ("sold_id", "=", False),
            ("property_id", "!=", False),
            ("tenancy_id", "=", False),
        ])
        for move in moves:
            contracts = Contract.search([
                ("property_id", "=", move.property_id.id),
                ("state", "not in", ["cancelled", "refunded"]),
            ])
            if len(contracts) == 1:
                move.sold_id = contracts.id
                linked += 1

    _logger.info("19.0.2.98: property-fallback linked %s move(s) to contracts", linked)

    every = Move.search([
        ("move_type", "in", MOVE_TYPES),
        ("state", "=", "posted"),
        ("sold_id", "!=", False),
        ("property_id", "=", False),
    ])
    if every:
        every.modified(["sold_id"])
        every.flush_recordset(["property_id", "project_id", "property_unit_no"])
