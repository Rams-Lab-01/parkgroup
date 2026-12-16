{
    'name': 'SGC HR: Commission from the employee contract',
    'version': '19.0.1.0.1',
    'summary': 'HR sets commission eligibility and rate on the employee contract; signed deals fill the commission lines from it',
    'category': 'Human Resources',
    'author': 'SGC TECH AI',
    'license': 'LGPL-3',
    'depends': ['hr', 'sgc_property_lead_journey', 'sgc_sales_compliance_gate'],
    'data': [
        'views/hr_views.xml',
        'views/sale_contract_views.xml',
    ],
    'installable': True,
}
