{
    'name': 'Intercompany Status Report',
    'summary': 'Intercompany status and unreconciled items in the Heritage dynamic report viewer, '
               'with drill-down to journal items, PDF and XLSX',
    'version': '19.0.1.0.2',
    'category': 'Accounting/Accounting',
    'author': 'SGC TECH AI',
    'license': 'LGPL-3',
    'depends': ['sgc_intercompany', 'eh_account_dynamic_reports'],
    'data': ['data/report.xml'],
    'assets': {
        'web.assets_backend': ['sgc_intercompany_report/static/src/drilldown_patch.js'],
    },
    'installable': True,
}
