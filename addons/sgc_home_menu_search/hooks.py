# -*- coding: utf-8 -*-
"""Set the home menu as every active internal user's Home Action.

Odoo's webclient opens ``res.users.action_id`` (advertised as
``session_info.home_action_id``) whenever the plain ``/odoo`` URL is loaded
without an explicit action in the URL state - which is exactly the case after
login (``_get_login_redirect_url`` redirects to ``/odoo``).

Loading that action goes through the action registry entry with tag ``menu``
registered by community_enterprise_theme_lite_pr, i.e. the home menu
(app grid) is rendered. Without a Home Action, the webclient instead falls
back to ``loadState()``, which may restore the last opened app from
``sessionStorage.menu_id`` - the behaviour this module removes.
"""


def set_home_menu_action(env):
    """Write the home-menu client action to active internal users.

    Share (portal) users never reach ``/odoo`` and are skipped, as are
    archived users.
    """
    action = env.ref('sgc_home_menu_search.action_home_menu', raise_if_not_found=False)
    if not action:
        return
    users = env['res.users'].with_context(active_test=True).search([
        ('share', '=', False),
        ('action_id', '!=', action.id),
    ])
    if users:
        users.sudo().write({'action_id': action.id})


def post_init_set_home_action(env):
    """post_init_hook: run for every fresh install of this module."""
    set_home_menu_action(env)
