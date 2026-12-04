{
    "name": "SGC PGRE Financial Sync",
    "version": "19.0.1.4.0",
    "category": "Accounting",
    "summary": "One-way sync engine pulling deltas from remote Odoo 18 (pgre.odoo.com) "
               "into local Odoo 19: accounting moves/payments, CRM opportunities, "
               "sale contracts and property inventory, using an ID-binding table.",
    "author": "SGC TECH AI",
    "license": "OPL-1",
    "depends": [
        "account",
        "mail",
        "crm",
        "sgc_escrow",  # unit/project fields on account.payment (and, through it, the property models)
        "sgc_offplan_rental_property_management",
        "sgc_property_eoi_workflow",  # sale.contract journey states EOI -> SPA -> handover
    ],
    "data": [
        "security/ir.model.access.csv",
        "data/ir_cron.xml",
        "views/pgre_sync_views.xml",
        "views/unit_views.xml",
        "views/menus.xml",
    ],
    "installable": True,
    "application": False,
    "auto_install": False,
}