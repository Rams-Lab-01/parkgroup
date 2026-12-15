{
    'name': 'SGC UI: Print, Save and Discard buttons',
    'version': '19.0.1.3.0',
    'summary': 'Print dropdown in the form header (reports + the form\'s own print buttons); labelled Save and Discard buttons',
    'category': 'Hidden',
    'license': 'LGPL-3',
    'author': 'SGC TECH AI',
    'depends': ['web'],
    'assets': {
        'web.assets_backend': [
            'sgc_ui_action_buttons/static/src/form_print.js',
            'sgc_ui_action_buttons/static/src/action_buttons.xml',
            'sgc_ui_action_buttons/static/src/action_buttons.scss',
        ],
    },
    'installable': True,
}
