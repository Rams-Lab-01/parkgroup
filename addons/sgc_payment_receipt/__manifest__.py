{
    "name": "SGC Payment Receipt",
    "version": "19.0.1.5.0",
    "category": "Accounting/Property Management",
    "summary": "Real-estate customer payment receipt: unit, contract, instalment "
               "allocation table and contract position on one A4 page.",
    "author": "SGC TECH AI",
    "license": "OPL-1",
    "depends": [
        "account",
        "sgc_offplan_rental_property_management",
        "sgc_report_standard",
    ],
    "data": [
        "report/payment_receipt.xml",
        "report/invoice.xml",
        "report/payment_receipt_joint_purchaser.xml",
        "report/sales_offer.xml",
        "views/property_details_view.xml",
        "views/property_project_view.xml",
        "views/account_payment_view.xml",
        "views/account_move_view.xml",
    ],
    "assets": {
        "web.assets_backend": ["sgc_payment_receipt/static/src/scss/print_voucher.scss"],
    },
    "installable": True,
    "application": False,
    "auto_install": False,
}
