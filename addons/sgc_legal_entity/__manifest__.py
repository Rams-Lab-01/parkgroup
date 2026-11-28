{
    'name': 'Park Group Legal Entity Routing',
    'version': '19.0.1.0.2',
    'category': 'Accounting',
    'summary': 'Bill each project in the company that legally owns it (as PGRE does) and refuse wrong-company invoices',
    'author': 'SGC TECH AI',
    'license': 'LGPL-3',
    'depends': ['sgc_offplan_rental_property_management'],
    'data': ['views/property_project_views.xml'],
    'post_init_hook': 'post_init_hook',
    'installable': True,
}
