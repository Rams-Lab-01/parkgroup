{
    "name": "SGC Brand - Park Group print standard",
    "version": "19.0.1.1.0",
    "category": "Reporting",
    "summary": "One owner for the Park Group print design: letterhead, navy footer band and "
               "the navy / gold colour and font tokens every printable document uses.",
    "author": "SGC TECH AI",
    "license": "OPL-1",
    "depends": [
        "accounting_pdf_reports",
        "web",
        # financial reports that get the letterhead (report/financial_reports.xml)
        "eh_account_dynamic_reports",
        "om_account_reconcile",
        "om_account_cash_forecast",
    ],
    "data": [
        "report/brand.xml",
        "report/financial_reports.xml",
    ],
    "installable": True,
    "application": False,
    "auto_install": False,
}
