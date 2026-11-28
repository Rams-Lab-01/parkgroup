# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
{
    "name": "SGC - Sales Compliance Gates",
    "description": """
Sales compliance gates for the Parkgroup off-plan platform.

A single, auditable source of truth for "is this party allowed to transact?".

  * R1  no sale contract may be created unless the main buyer AND the joint
       buyer (when there is one) have their own approved KYC application and
       a cleared screening result
  * R2  the SPA may not be issued unless KYC, screening and the risk
       assessment are all processed for every buyer
  * R3  a commission may only be billed when the sale is SPA signed, at least
       the standard percentage of proven collection has been received, and both
       the customer and the beneficiary are registered and KYC-cleared.
       Management (FM / GCFO / CEO) may override, through a warning dialog
       that lists every unmet condition and records a mandatory reason
  * R4  on account.payment and account.move, choosing the unit resolves the
       governing sale contract and populates the buyer and joint-buyer details
  * R5  commission VAT follows the beneficiary: an individual freelance agent
       carries no VAT, a registered company with a valid TRN carries 5%

The module is deliberately spine-agnostic: it works against the installed
``sgc_property_eoi_workflow`` contract spine and against the local
``sgc_property_eoi`` rewrite, and it only reads fields that exist in both.

Gates run in three modes - ``off``, ``shadow`` (evaluate and report, but do not
block) and ``enforce`` - so the rules can be introduced against live data
before they can stop a transaction.
    """,
    "summary": "KYC, screening and registration gates on the sales, SPA and commission flows",
    "version": "19.0.1.2.4",
    "author": "SGC TECH AI",
    "company": "SGC TECH AI",
    "maintainer": "SGC TECH AI",
    "website": "https://sgctech.ai",
    "support": "bran@sgctech.ai",
    "category": "Real Estate",
    "depends": [
        "account",
        "sgc_offplan_rental_property_management",
        "sgc_unit_link",
        "aml_compliance",
        "sgc_broker_registration",
    ],
    "data": [
        "security/sgcc_security.xml",
        "security/ir.model.access.csv",
        "data/ir_config_parameter_data.xml",
        "views/res_partner_views.xml",
        "views/sale_contract_views.xml",
        "views/compliance_access_menus.xml",
        "views/commission_line_views.xml",
        "views/account_views.xml",
        "views/compliance_case_views.xml",
        "views/compliance_override_views.xml",
        "views/compliance_settings_views.xml",
    ],
    "installable": True,
    "application": True,
    "auto_install": False,
    "license": "OPL-1",
}
