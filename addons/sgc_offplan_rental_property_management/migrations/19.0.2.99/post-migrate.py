# -*- coding: utf-8 -*-
"""Wire payment/credit entries to a contract via their reconciled invoice.

Payment entries were imported without ``sold_id``. Where an entry's line is
reconciled against a posted invoice that already carries ``sold_id``, the
payment unambiguously belongs to that invoice's contract. We link the entry to
that contract when the reconciled invoices resolve to exactly ONE distinct
contract (ambiguous multi-contract entries are left untouched).

Idempotent: only NULL sold_id entries are considered.
"""
import logging

_logger = logging.getLogger(__name__)

RECONCILE_SQL = """
WITH rec AS (
    SELECT m.id AS entry_id, inv.sold_id AS sold_id
    FROM account_move m
    JOIN account_move_line l ON l.move_id = m.id
    JOIN account_partial_reconcile r
      ON l.id = r.debit_move_id OR l.id = r.credit_move_id
    JOIN account_move_line l2
      ON l2.id = CASE WHEN r.debit_move_id = l.id THEN r.credit_move_id ELSE r.debit_move_id END
    JOIN account_move inv ON inv.id = l2.move_id AND inv.sold_id IS NOT NULL
    WHERE m.move_type = 'entry'
      AND m.state = 'posted'
      AND m.sold_id IS NULL
      AND l2.move_id <> m.id
)
SELECT entry_id, MIN(sold_id)
FROM rec
GROUP BY entry_id
HAVING COUNT(DISTINCT sold_id) = 1
"""


def migrate(cr, version):
    if not version:
        return
    from odoo import api, SUPERUSER_ID

    env = api.Environment(cr, SUPERUSER_ID, {})

    cr.execute(RECONCILE_SQL)
    rows = cr.fetchall()

    Move = env["account.move"]
    linked = 0
    for entry_id, contract_id in rows:
        move = Move.browse(entry_id)
        if move.exists() and not move.sold_id:
            move.sold_id = contract_id
            linked += 1
    _logger.info("19.0.2.99: linked %s/%s payment entries via reconciliation", linked, len(rows))

    every = Move.search([
        ("move_type", "=", "entry"),
        ("state", "=", "posted"),
        ("sold_id", "!=", False),
        ("property_id", "=", False),
    ])
    if every:
        every.modified(["sold_id"])
        every.flush_recordset(["property_id", "project_id", "property_unit_no"])
