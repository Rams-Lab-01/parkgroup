from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

ACTIVITY = 'sgc_broker_registration.mail_activity_broker_onboarding'


@tagged('post_install', '-at_install')
class TestBrokerOnboarding(TransactionCase):

    def setUp(self):
        super().setUp()
        self.group = self.env.ref('sgc_broker_registration.group_broker_onboarding')
        self.group.user_ids = [(5, 0, 0)]
        self.env['ir.config_parameter'].set_param('sgc_broker.onboarding_last_user_id', '0')
        self.officer = self._user('officer', 'sgc_broker_registration.group_broker_officer')
        self.sales = [self._user('sales%d' % i) for i in range(3)]
        self.env['sgc.broker.document.type'].search([]).required = False     # documents are tested elsewhere
        self.count = 0

    def _user(self, login, group='base.group_user'):
        return self.env['res.users'].create({
            'name': login.title(), 'login': login, 'email': '%s@example.com' % login,
            'group_ids': [(6, 0, [self.env.ref(group).id])]})

    def _app(self, **vals):
        """An application ready for approval."""
        self.count += 1
        return self.env['sgc.broker.application'].create({
            'applicant_type': 'individual', 'email': 'b%d@broker.test' % self.count,
            'full_name': 'Broker %d' % self.count, 'state': 'in_review', **vals}).with_user(self.officer)

    def _todo(self, app):
        return app.partner_id.sudo().activity_ids.filtered(lambda a: a.activity_type_id == self.env.ref(ACTIVITY))

    def _mails(self, user):
        return self.env['mail.mail'].search([('subject', '=like', 'New broker to onboard%'),
                                             ('email_to', 'ilike', user.email)])

    def test_round_robin_gives_everyone_a_turn(self):
        self.group.user_ids = [(6, 0, [u.id for u in self.sales])]
        picked = []
        for _i in range(5):
            app = self._app()
            app.action_approve()
            picked.append(app.onboarding_user_id)
        a, b, c = self.sales
        self.assertEqual(picked, [a, b, c, a, b])

    def test_chosen_salesperson_is_kept_and_does_not_use_a_turn(self):
        self.group.user_ids = [(6, 0, [u.id for u in self.sales])]
        chosen = self._app(onboarding_user_id=self.sales[2].id)
        chosen.action_approve()
        self.assertEqual(chosen.onboarding_user_id, self.sales[2])
        auto = self._app()
        auto.action_approve()
        self.assertEqual(auto.onboarding_user_id, self.sales[0])

    def test_salesperson_and_broker_are_notified(self):
        self.env.company.logo = False       # the internal email must not need a company logo
        app = self._app(onboarding_user_id=self.sales[0].id)
        self.assertFalse(self._mails(self.sales[0]), 'nothing before approval')
        last = self.env['mail.mail'].search([], order='id desc', limit=1).id or 0
        app.action_approve()
        self.assertEqual(app.partner_id.user_id, self.sales[0])
        self.assertEqual(self._todo(app).user_id, self.sales[0])
        self.assertEqual(len(self._todo(app)), 1)
        self.assertIn('broker portal', self._todo(app).note)
        self.assertEqual(len(self._mails(self.sales[0])), 1)
        self.assertIn('Broker 1', self._mails(self.sales[0]).body_html)
        new = self.env['mail.mail'].search([('id', '>', last)])
        to_sales = new.filtered(lambda m: self.sales[0].email in (m.email_to or '')
                                or self.sales[0].partner_id in m.recipient_ids)
        self.assertEqual(len(to_sales), 1, 'one email to the salesperson, not three')
        to_broker = new.filtered(lambda m: 'b1@broker.test' in (m.email_to or '') or app.partner_id in m.recipient_ids)
        self.assertEqual(len(to_broker), 1)
        self.assertIn(self.sales[0].email, to_broker.body_html)
        self.assertNotIn('Phone', to_broker.body_html, 'no empty phone line')
        internal = new.filtered(lambda m: 'agreement and NOC' in (m.subject or ''))
        self.assertIn(self.sales[0].email, internal.body_html)

    def test_reassigning_moves_the_todo_and_tells_the_new_person(self):
        app = self._app(onboarding_user_id=self.sales[0].id)
        app.action_approve()
        app.onboarding_user_id = self.sales[1]
        self.assertEqual(self._todo(app).user_id, self.sales[1])
        self.assertEqual(app.partner_id.user_id, self.sales[1])
        self.assertEqual(len(self._mails(self.sales[1])), 1)

    def test_empty_group_asks_for_a_choice(self):
        app = self._app()
        with self.assertRaises(UserError):
            app.action_approve()
        self.assertEqual(app.state, 'in_review')

    def test_archived_and_other_company_members_are_skipped(self):
        self.group.user_ids = [(6, 0, [u.id for u in self.sales])]
        self.sales[0].active = False
        other = self.env['res.company'].create({'name': 'Other Co'})
        self.sales[1].write({'company_ids': [(6, 0, [other.id])], 'company_id': other.id})
        app = self._app()
        app.action_approve()
        self.assertEqual(app.onboarding_user_id, self.sales[2])
