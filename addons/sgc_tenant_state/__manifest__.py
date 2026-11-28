{
    "name": "SGC Tenant State",
    "summary": "Layer 3 account state inside a tenant: warnings, verified badge and read-only mode.",
    "description": """
Installed in every Layer 3 tenant database (sgc_rent_mt). The tenant receiver on vps-root
writes the state that SGC's Odoo decided (one row in ``sgc_tenant_state``); this module:

* shows a badge in the top bar - green "Verified" once the trade licence is approved,
  amber while documents are pending or under review, red when payment is overdue;
* shows a sticky warning when payment is overdue;
* enforces Read-only (MSA section 6): users can log in, view, search and export, but
  cannot create, change or delete records.

It never decides anything by itself and never talks to SGC's Odoo.
""",
    "version": "19.0.1.0.0",
    "author": "SGC TECH AI",
    "website": "https://sgctech.ai",
    "license": "LGPL-3",
    "category": "Hidden",
    "depends": ["base", "web", "mail"],
    "data": [
        "security/ir.model.access.csv",
        "data/tenant_state_data.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "sgc_tenant_state/static/src/tenant_status.js",
            "sgc_tenant_state/static/src/tenant_status.xml",
        ],
    },
    "installable": True,
    "auto_install": False,
    "application": False,
}
