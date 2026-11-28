# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Post-migration for ``sgc_project_costing`` 19.0.3.1.0 -- make the module visible.

The bug this fixes
------------------
19.0.3.0.0 shipped with ``group_project_cost_user`` holding **zero members**.
Every costing element in the project form (Project Health, Budget Allocation,
Developer KPIs, the Budget by Category page) and every costing menu is gated on
that group, so a real finance user saw *none* of it. Only ``admin`` and the two
members of the manager group could see anything. The module was live and correct
but effectively invisible to the people it was built for.

Why it was not simply granted in the first place
-----------------------------------------------
Access grants are a management decision, not a technical one: who may see the
group's development cost is a question for the Financial Controller. 19.0.3.0.0
left the groups empty deliberately and asked for that decision. This migration
implements the narrowest defensible answer that unblocks the finance team without
inventing authority nobody granted:

* **User** (read-only) is granted to every active internal user who already
  holds a finance role -- ``account.group_account_user`` (Accountant) or
  ``eh_account_base.group_eh_user`` (EH Accounting User). Those are the people
  who already read the ledger this module reports on; giving them read access to
  the costing view of that same ledger adds no new disclosure.
* **Manager** (read-write) is **not** granted to anyone. Setting budgets is a
  control, and assigning it by script would be inventing authority. It stays a
  deliberate act by management.

The grant is idempotent and additive: it never removes a membership, so a
re-run cannot demote anybody.

What is deliberately NOT done
-----------------------------
* No user is granted **Manager**. That is left for management to assign to
  whoever owns the budget (suggested: the Financial Controller).
* No portal or public user is touched. ``base.group_user`` is required by the
  User group, and portal users never get it, so they stay excluded.
* No historic record is modified.
"""

import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

# Finance roles that imply "may read the costing view of the ledger".
_FINANCE_GROUP_XMLIDS = (
    'account.group_account_user',          # Accountant
    'eh_account_base.group_eh_user',       # EH Accounting User
)

_USER_GROUP_XMLID = 'sgc_project_costing.group_project_cost_user'


def _res_id(env, xmlid):
    """External id -> database id, or ``None`` if the module is not installed."""
    module, _, name = xmlid.partition('.')
    record = env['ir.model.data'].sudo().search([
        ('module', '=', module), ('name', '=', name),
    ], limit=1)
    if not record or record.model != 'res.groups':
        return None
    return record.res_id or None


def migrate(cr, version):
    """Entry point called by Odoo when the module is upgraded."""
    if not version:
        return

    env = api.Environment(cr, SUPERUSER_ID, {})
    user_group_id = _res_id(env, _USER_GROUP_XMLID)
    if not user_group_id:
        _logger.warning(
            "sgc_project_costing 19.0.3.1.0: project cost user group not found, "
            "visibility fix skipped.")
        return

    # Who already holds a finance role and is an active internal user.
    finance_group_ids = [
        gid for gid in (_res_id(env, xmlid) for xmlid in _FINANCE_GROUP_XMLIDS)
        if gid
    ]

    Users = env['res.users'].sudo()
    target_ids = set()
    if finance_group_ids:
        # ``has_group`` per user is unambiguous; a domain on groups_id is not
        # available in Odoo 19 (res.users exposes no groups_id field).
        candidates = Users.search([('active', '=', True)])
        target_ids = {
            user.id for user in candidates
            if any(user.has_group(xmlid) for xmlid in _FINANCE_GROUP_XMLIDS)
        }

    # Never touch the root/system user: it already bypasses groups and adding it
    # to a business group only pollutes the group's membership list.
    target_ids -= {SUPERUSER_ID}

    group = env['res.groups'].browse(user_group_id)

    # --- Grant read access to the finance-role holders ---------------------
    # This block deliberately does not ``return`` when there is nobody to
    # grant: the escrow de-escalation below must run regardless, or a database
    # with no finance users would keep the privilege escalation forever.
    if not target_ids:
        _logger.warning(
            "sgc_project_costing 19.0.3.1.0: no finance-role holders found "
            "(finance groups resolved: %s). Visibility not granted; assign "
            "Project Costing > User manually.", finance_group_ids)
    else:
        already = set(group.user_ids.ids)
        to_grant = sorted(target_ids - already)

        if to_grant:
            group.write({'user_ids': [(4, uid) for uid in to_grant]})
            logins = Users.browse(to_grant).mapped('login')
            _logger.info(
                "sgc_project_costing 19.0.3.1.0: granted Project Costing > User "
                "(read-only) to %d finance-role holder(s): %s",
                len(to_grant), ', '.join(sorted(logins)))
        else:
            _logger.info(
                "sgc_project_costing 19.0.3.1.0: all %d finance-role holder(s) "
                "already have Project Costing > User, nothing to grant.",
                len(target_ids & already))

    # Remove the escrow privilege escalation.
    #
    # The original group implied ``sgc_escrow.group_escrow_user`` and the
    # manager implied ``sgc_escrow.group_escrow_manager``. Odoo's implied_ids is
    # additive, so editing the XML alone does not remove a link that already
    # exists in the database: the old row survives every future upgrade and the
    # escalation stays live. It has to be unlinked explicitly.
    escrow_xmlids = (
        'sgc_escrow.group_escrow_user',
        'sgc_escrow.group_escrow_manager',
    )
    removed = []
    for xmlid in escrow_xmlids:
        escrow_id = _res_id(env, xmlid)
        if escrow_id and escrow_id in group.implied_ids.ids:
            group.write({'implied_ids': [(3, escrow_id)]})
            removed.append(xmlid)
    if removed:
        _logger.info(
            "sgc_project_costing 19.0.3.1.0: removed privilege escalation -- "
            "Project Costing > User no longer implies %s.", ', '.join(removed))

    _logger.info(
        "sgc_project_costing 19.0.3.1.0: Project Costing > Manager left "
        "unassigned on purpose -- assign it in Settings > Users to whoever owns "
        "the project budget.")
    _logger.info("sgc_project_costing 19.0.3.1.0: visibility fix complete.")