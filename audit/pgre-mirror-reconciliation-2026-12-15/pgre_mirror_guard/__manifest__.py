{
    'name': 'PGRE Mirror Guard',
    'version': '19.0.1.0.0',
    'category': 'Hidden',
    'summary': 'Clone-only: hourly check that receipts, entries, invoices and '
               'allocations equal pgre.odoo.com; repairs from PGRE and logs the rest',
    'depends': ['sgc_pgre_sync', 'account'],
    'data': ['data/ir_cron.xml'],
    'license': 'LGPL-3',
    'installable': True,
}
