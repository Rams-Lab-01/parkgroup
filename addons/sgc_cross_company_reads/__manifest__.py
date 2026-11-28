# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
{
    "name": "SGC Cross-Company Reads",
    "summary": "Keeps the live contract fields readable when the accounting records behind them belong to another company of the same group.",
    "description": """
The Parkgroup estate keeps its sale contracts and its properties in the holding
company, but the customer invoice of a contract is raised by the operating
entity that sold the unit. The invoice of a contract therefore regularly
belongs to another company of the same group.

Odoo scopes ``account.move`` with the global ``Account Entry`` rule
``[('company_id', 'in', company_ids)]``, where ``company_ids`` is the set of
companies that are *active* for the user. Reading such an invoice raises an
AccessError, even for a user who may read the contract itself.

Only the *live* computed fields are affected, because Odoo computes a stored
field as the superuser by default (``compute_sudo`` defaults to ``store``) and
a live one as the user. The stored siblings - ``balance_due``,
``collection_pct``, ``overall_payment_state``, ``last_activity_date``,
``total_paid`` - are therefore read from the database and never touch the
invoice rows. As long as one live field remains, reading the list of sale
contracts raises, the web client drops the list and silently falls back to the
home action: the contracts look empty and no error is shown anywhere.

This module marks the live fields ``compute_sudo``, which puts them back on
the same footing as their stored siblings. The computation then runs as the
superuser, so the record rule of the *other* company cannot block it, while
the computation itself still only touches the invoices of the contracts being
read.

Requires ``sgc_offplan_rental_property_management`` 19.0.2.100 or later,
which is the version that introduced the live fields.
""",
    "version": "19.0.1.0.0",
    "author": "SGC TECH AI",
    "website": "https://sgctech.ai",
    "license": "LGPL-3",
    "category": "Hidden",
    "depends": ["sgc_offplan_rental_property_management"],
    "data": [],
    "installable": True,
    "auto_install": False,
    "application": False,
}
