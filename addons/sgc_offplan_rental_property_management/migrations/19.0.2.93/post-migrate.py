# -*- coding: utf-8 -*-
"""Backfill the stored unit/project link on invoices that carry a sale contract.

The 19.0.2.79 data migration wrote sold_id / sold_property_id / project_id with
raw SQL, which bypassed the ORM and therefore never populated the stored-compute
field ``property_id`` (nor its dependents ``project_id`` / ``property_unit_no``)
on those rows. This recomputes the link for every out_invoice that has a sale
contract but no unit. It is intentionally scoped: it never touches rental
invoices (tenancy_id) nor invoices that already carry a unit, and it is
idempotent (re-running finds nothing to do).
"""
import logging

_logger = logging.getLogger(__name__)

DOMAIN = [
    ("move_type", "=", "out_invoice"),
    ("sold_id", "!=", False),
    ("property_id", "=", False),
]


def migrate(cr, version):
    if not version:
        return
    from odoo import api, SUPERUSER_ID

    env = api.Environment(cr, SUPERUSER_ID, {})
    Move = env["account.move"]

    todo = Move.search(DOMAIN)
    _logger.info(
        "19.0.2.93: backfilling unit/project link on %s sale-linked invoices",
        len(todo),
    )
    if todo:
        # Mark the compute dependency dirty so the ORM recomputes property_id,
        # project_id and the related property_unit_no, then persist them.
        todo.modified(["sold_id"])
        todo.flush_recordset(["property_id", "project_id", "property_unit_no"])
        env.cr.commit()

    _logger.info(
        "19.0.2.93: sale-linked invoices still without a unit = %s",
        Move.search_count(DOMAIN),
    )
