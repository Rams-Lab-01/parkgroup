# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Make the live contract fields readable across the companies of the estate.

The Parkgroup estate keeps its sale contracts and its properties in the
holding company, but the customer invoice of a contract is raised by the
operating entity that sold the unit. The invoice of a contract therefore
regularly belongs to another company of the same group.

Odoo scopes ``account.move`` with the global ``Account Entry`` rule
``[('company_id', 'in', company_ids)]``, where ``company_ids`` is the set of
companies that are *active* for the user. Reading such an invoice raises an
AccessError, even for a user who may read the contract itself.

Only the *live* computed fields are affected. Their stored siblings
(``balance_due``, ``collection_pct``, ``overall_payment_state``,
``last_activity_date``, ``total_paid``) are read from the database and never
touch the invoice rows, so they keep working. As long as one live field
remains, reading the list of sale contracts raises, the web client drops the
list and silently falls back to the home action - the contracts look empty
and no error is shown anywhere.

The fields below are therefore marked ``compute_sudo``. The computation runs
as the superuser, which skips the record rule of the *other* company for the
duration of the computation, while the computation itself still only touches
the invoices of the contracts being read. A computed field with
``compute_sudo=True`` is cached under the user's id, so the caller reads the
value from that same cache entry.

Only the attributes that have to change are restated. The rest of each field
definition - the compute method, the store flag, the help text - is inherited
from ``sgc_offplan_rental_property_management``.
"""

from odoo import fields, models


class SaleContract(models.Model):
    _inherit = 'sale.contract'

    # Date of the most recent payment actually received on the contract.
    last_payment_date = fields.Date(
        compute_sudo=True,
    )

    # The customer invoices raised from the installment schedule, and their
    # count. Both are read through the installment lines, so both reach
    # ``account.move``.
    invoice_ids = fields.Many2many(
        compute_sudo=True,
    )
    invoice_count = fields.Integer(
        compute_sudo=True,
    )

    # The vendor bills raised for the commission of this contract, and their
    # count. Same story.
    commission_bill_ids = fields.Many2many(
        compute_sudo=True,
    )
    commission_bill_count = fields.Integer(
        compute_sudo=True,
    )
