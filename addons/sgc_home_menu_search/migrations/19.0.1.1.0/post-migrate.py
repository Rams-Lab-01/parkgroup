# -*- coding: utf-8 -*-
"""19.0.1.1.0: set the home menu as active internal users' Home Action."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    action = env.ref('sgc_home_menu_search.action_home_menu', raise_if_not_found=False)
    if not action:
        return
    users = env['res.users'].with_context(active_test=True).search([
        ('share', '=', False),
        ('action_id', '!=', action.id),
    ])
    if users:
        users.sudo().write({'action_id': action.id})
