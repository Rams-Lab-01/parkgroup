# -*- coding: utf-8 -*-
from odoo.tests.common import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestIntercompanyWizardAccess(TransactionCase):
    """Odoo 19 needs an access row for transient models too: without one, nobody but the
    superuser can open the wizard (the settlement and setup wizards were unusable)."""

    def test_users_and_managers_can_open_their_wizards(self):
        user = new_test_user(self.env, 'ic_user', groups='base.group_user,sgc_intercompany.group_intercompany_user')
        manager = new_test_user(self.env, 'ic_manager', groups='base.group_user,sgc_intercompany.group_intercompany_manager')
        for who, models in (
            (user, ('intercompany.settlement.wizard', 'intercompany.match.wizard', 'intercompany.loan.repayment.wizard')),
            (manager, ('intercompany.config.wizard', 'intercompany.config.member', 'intercompany.config.tax',
                       'intercompany.backfill.wizard')),
        ):
            for model in models:
                self.assertTrue(self.env[model].with_user(who).has_access('create'), '%s cannot open %s' % (who.login, model))
