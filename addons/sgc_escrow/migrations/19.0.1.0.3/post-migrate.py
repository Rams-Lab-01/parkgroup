# -*- coding: utf-8 -*-
"""Link escrow allocations to their sale contract.

Most escrow allocations carry a unit (property.details) but no contract_id, which
breaks the escrow-vs-collection reconciliation that travels through
``allocation.contract_id``. This migration sets contract_id from the allocation's
unit whenever that unit has exactly ONE non-cancelled sale contract.

Idempotent: only rows with a NULL contract_id are considered.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    from odoo import api, SUPERUSER_ID

    env = api.Environment(cr, SUPERUSER_ID, {})
    Contract = env["sale.contract"]
    Allocation = env["escrow.allocation"]

    todo = Allocation.search([("contract_id", "=", False), ("unit_id", "!=", False)])
    linked = 0
    for allocation in todo:
        contracts = Contract.search([
            ("property_id", "=", allocation.unit_id.id),
            ("state", "not in", ["cancelled", "refunded"]),
        ])
        if len(contracts) == 1:
            allocation.contract_id = contracts.id
            linked += 1
    _logger.info("19.0.1.0.3: linked %s/%s escrow allocations to contracts", linked, len(todo))
