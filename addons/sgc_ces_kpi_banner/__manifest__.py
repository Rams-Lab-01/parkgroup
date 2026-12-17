# -*- coding: utf-8 -*-
{
    "name": "SGC - Salesperson KPI & Gates",
    "version": "19.0.2.3.0",
    "category": "CRM",
    "summary": "Monthly KPI targets and gates per salesperson (RM), with a floating KPI banner",
    "description": """
Salesperson KPI & Gates
=======================
One scorecard per salesperson (Relationship Manager). The scorecard holds a
monthly target for each KPI and a short list of gates. A gate is ready when
every KPI was met for a number of consecutive months; the manager then marks
it passed or failed.

KPIs are measured on the CRM leads where the RM is the Salesperson, so work
keyed by an assistant on the RM's leads counts for the RM. Contract KPIs (EOI,
reservation, SPA) and collections come from sale.contract when the property
module is installed, and read 0 otherwise.
""",
    "author": "SGC Tech AI",
    "website": "https://sgctech.ai",
    "license": "LGPL-3",
    "depends": ["base", "web", "mail", "crm", "account"],
    "data": [
        "security/security.xml",
        "security/ir.model.access.csv",
        "data/data.xml",
        "views/scorecard_views.xml",
        "views/crm_lead_views.xml",
        "views/res_config_settings_views.xml",
        "views/menu.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "sgc_ces_kpi_banner/static/src/salesperson_kpi_banner/*",
        ],
    },
    "installable": True,
    "application": False,
}
