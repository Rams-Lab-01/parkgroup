{
    'name': 'Overdue Payment Follow-up (All Projects)',
    'version': '19.0.1.0',
    'summary': 'Email template + Send Overdue Email button on sale contracts',
    'category': 'Sales',
    'depends': ['sale', 'mail', 'sgc_offplan_rental_property_management', 'sgc_property_eoi_workflow'],
    'data': [
        'data/mail_template.xml',
        'views/sale_contract_views.xml',
    ],
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}