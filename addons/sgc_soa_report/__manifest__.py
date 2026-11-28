# -*- coding: utf-8 -*-
{
    "name": "SGC - Statement of Account (SOA)",
    "version": "19.0.1.0.0",
    "category": "Accounting/Accounting",
    "summary": "Premium partner Statement of Account: period ledger, opening/closing, "
               "ageing, payment allocations, property filter - PDF and Excel",
    "author": "SGC TECH AI",
    "license": "OPL-1",
    "depends": [
        "account",
        "mail",
        "report_xlsx",
        "sgc_report_standard",
    ],
    "data": [
        "security/ir.model.access.csv",
        "wizard/soa_wizard_views.xml",
        "views/res_partner_views.xml",
        "report/soa_paperformat.xml",
        "report/soa_actions.xml",
        "report/soa_templates.xml",
    ],
    "installable": True,
    "application": False,
    "auto_install": False,
}
