{
    "name": "SGC Unit Link",
    "version": "19.0.1.1.1",
    "category": "Accounting/Property Management",
    "summary": "Connect invoices and payments to a unit by hand - only when unit "
               "detection failed (no contract/tenancy or invoice attribution). The "
               "link is always the Project + Unit pair.",
    "author": "SGC TECH AI",
    "license": "OPL-1",
    "depends": [
        "account",
        "sgc_escrow",  # unit/project on account.payment; brings sgc_offplan_rental_property_management (unit/project on account.move)
    ],
    "data": [
        "security/ir.model.access.csv",
        "wizard/unit_link_wizard_views.xml",
        "views/unit_link_views.xml",
    ],
    "installable": True,
    "application": False,
    "auto_install": False,
}
