# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
{
    "name": "SGC - Off-Plan Registration",
    "summary": "Land-authority registration tracking (Oqood / DARI / SRERD) for off-plan SPAs",
    "description": """
Off-Plan Registration (UAE)
===========================

Tracks the land-authority registration of an off-plan unit sale on the
``sale.contract`` (the SPA), per emirate:

* Oqood (Dubai), DARI (Abu Dhabi), SRERD (Sharjah) and the other emirates.
* Status workflow: Pending -> Submitted -> Issued -> Converted to Title Deed,
  with Reject / Cancel / Reset (manager only).
* Deadline derived from the SPA date, per the emirate rule; daily reminders and
  overdue escalation.
* Certificate number / date / file, registration fees and customer sharing with
  an internal share log and a portal request/download flow.

Design notes
------------
* The registration lives on the contract (one registration per transaction), so a
  resale creates a new contract and a new registration; nothing is overwritten.
* The per-emirate rule is a first-class model (``offplan.registration.rule``),
  manager-managed, one row per emirate.
* This module never changes the contract state machine; it only observes the
  ``state`` field and reacts.
""",
    "version": "19.0.1.0.1",
    "author": "SGC TECH AI",
    "company": "SGC TECH AI",
    "maintainer": "SGC TECH AI",
    "website": "https://sgctech.ai",
    "support": "bran@sgctech.ai",
    "category": "Real Estate",
    "license": "OPL-1",
    "depends": [
        "base",
        "mail",
        "portal",
        "sgc_offplan_rental_property_management",
        "sgc_property_eoi_workflow",
    ],
    "data": [
        # Security first: ACL rows must exist before any model is used.
        "security/ir.model.access.csv",
        "security/security.xml",
        # Reference data. (Rules are seeded from post_init_hook, so an emirate
        # row is only ever created when missing - manager edits are preserved.)
        "data/offplan_registration_sequence.xml",
        "data/offplan_registration_mail_templates.xml",
        "data/ir_cron.xml",
        # Own models (rules + share log) before the inherited contract views.
        "views/offplan_registration_rule_views.xml",
        "views/offplan_registration_share_log_views.xml",
        "views/sale_contract_views.xml",
        # Portal templates (inherit the contract detail page).
        "views/portal_templates.xml",
        # Menus last: they reference the actions defined above.
        "views/menus.xml",
    ],
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": True,
    "auto_install": False,
}
