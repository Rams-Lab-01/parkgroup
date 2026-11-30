{
    'name': 'SGC Finance Approval',
    'version': '19.0.1.1.0',
    'category': 'Accounting',
    'summary': 'Review and approval before posting invoices, bills and payments; '
               'a company reference on every accounting record and printout',
    'author': 'SGC TECH AI',
    'license': 'LGPL-3',
    'depends': ['account', 'sgc_pgre_sync', 'sgc_pdc_management', 'sgc_intercompany', 'sgc_escrow',
                'sgc_payment_receipt', 'sgc_offplan_rental_property_management', 'sgc_brand'],
    'data': [
        'security/groups.xml',
        'views/views.xml',
        'report/report.xml',
    ],
    'post_init_hook': 'post_init_hook',
    'installable': True,
}
