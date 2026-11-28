# -*- coding: utf-8 -*-
{
    'name': 'SGC Home Menu Search',
    'version': '19.0.1.1.0',
    'category': 'Themes/Backend',
    'summary': 'Fuzzy app and menu search on the home menu; removes the PRO upsell banner',
    'description': """
SGC Home Menu Search
=====================
The Community-to-Enterprise Lite theme hides a dummy input in the home menu
(no search) and shows an "Upgrade to PRO" footer banner. This module replaces
the dummy input with an Enterprise-style search:

* fuzzy, ranked filtering of the app grid while typing
* matching menus listed in a keyboard-navigable dropdown
* Enter opens the best result, ArrowUp/ArrowDown navigate, Escape clears
* the PRO upgrade banner is removed
* every active internal user lands on the home menu after login
  (their "Home Action" is set to the theme's menu client action)

The theme files themselves are not modified, so the module survives theme
updates.
""",
    'author': 'Park Group',
    'license': 'LGPL-3',
    'depends': ['web', 'community_enterprise_theme_lite_pr'],
    'data': ['data/actions.xml'],
    'post_init_hook': 'post_init_set_home_action',
    'assets': {
        'web.assets_backend': [
            'sgc_home_menu_search/static/src/home_menu_search.scss',
            'sgc_home_menu_search/static/src/home_menu_search.xml',
            'sgc_home_menu_search/static/src/home_menu_search.js',
        ],
    },
    'installable': True,
    'application': False,
    'auto_install': False,
}
