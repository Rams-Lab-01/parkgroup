# -*- coding: utf-8 -*-
{
    'name': 'Park Group Intercompany PGRE Automation',
    'version': '19.0.1.0.0',
    'category': 'Accounting',
    'summary': 'Auto-detects agency receipts from PGRE-synced payments and posts the two-sided intercompany entries',
    'author': 'SGC TECH AI',
    'website': 'https://parkgroup.sgctech.ai',
    'license': 'LGPL-3',
    'depends': ['sgc_intercompany', 'sgc_pgre_sync'],
    'data': [
        'views/intercompany_document_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}