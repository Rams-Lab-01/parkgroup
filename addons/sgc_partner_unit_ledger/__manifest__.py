{
    "name": "SGC Partner Unit Ledger",
    "version": "19.0.1.0.0",
    "category": "Accounting/Property Management",
    "summary": "Buyer ledger on the contact: every purchased unit with its invoices, receipts and "
               "balance, plus smart buttons to inspect the units.",
    "author": "SGC TECH AI",
    "license": "OPL-1",
    "depends": [
        "account",
        "sgc_offplan_rental_property_management",  # sale.contract, property.details, unit on account.move / account.payment
        "sgc_property_eoi_workflow",  # sale.contract.joint_buyer_id
    ],
    "data": [
        "security/ir.model.access.csv",
        "security/ledger_security.xml",
        "views/ledger_views.xml",
    ],
    "installable": True,
    "application": False,
    "auto_install": False,
}
