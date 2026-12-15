from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged

PNG = ('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==')


@tagged('post_install', '-at_install')
class TestOfferLetter(TransactionCase):

    def _applicant(self, **kw):
        boss = self.env['hr.employee'].create({'name': 'Test Manager'})
        dept = self.env['hr.department'].create({'name': 'Test Sales Admin', 'manager_id': boss.id})
        job = self.env['hr.job'].create({'name': 'Customer Relations Manager', 'department_id': dept.id})
        return self.env['hr.applicant'].create(dict({
            'partner_name': 'Test Candidate', 'email_from': 'candidate@example.invalid', 'job_id': job.id,
            'department_id': dept.id, 'offer_nationality_id': self.env.ref('base.ph').id,
            'availability': fields.Date.today() + timedelta(days=30), 'offer_basic': 4000,
            'offer_housing': 2000, 'offer_transport': 2000, 'offer_signatory_title': 'GCFO',
            'offer_passport_no': 'P1234567A',
        }, **kw))

    def _send(self, a):
        ctx = a.action_offer_send()['context']
        a.with_context(mark_offer_sent=ctx['mark_offer_sent']).message_post(body='offer')
        self.assertEqual(a.offer_state, 'sent')

    def test_sign_flow(self):
        a = self._applicant()
        self.assertEqual(a.offer_total, 8000)
        self.assertEqual(a.salary_proposed, 8000)                       # offer pay -> Proposed Salary
        self.assertEqual(a.offer_start_date, a.availability)            # availability -> commencement
        self.assertEqual(a.offer_reporting_to_id.name, 'Test Manager')  # department manager -> reporting to
        self.assertFalse(a.offer_missing)
        self.assertEqual(a.offer_passport_masked, '•••••567A')
        with self.assertRaises(UserError):  # no employee before the offer is signed
            a.create_employee_from_applicant()
        self._send(a)
        self.assertTrue(a.offer_ref and a.access_token)
        with self.assertRaises(UserError):  # terms frozen once sent
            a.offer_basic = 9000
        with self.assertRaises(UserError):
            a.sudo()._offer_accept('', PNG)
        att = a.sudo()._offer_accept('Test Candidate', PNG, ip='10.0.0.1')
        self.assertEqual(a.offer_state, 'signed')
        self.assertEqual(att.res_id, a.id)
        self.assertEqual(len(a.offer_signed_sha256), 64)
        with self.assertRaises(UserError):  # cannot sign twice
            a.sudo()._offer_accept('Someone Else', PNG)
        employee = self.env['hr.employee'].browse(a.create_employee_from_applicant()['res_id'])
        self.assertEqual(employee.passport_id, 'P1234567A')
        self.assertEqual(employee.wage, 4000)
        self.assertEqual(employee.parent_id, a.offer_reporting_to_id)
        self.assertEqual(employee.trial_date_end, a.offer_start_date + relativedelta(months=6, days=-1))

    def test_revise_rotates_link_and_expiry_blocks(self):
        a = self._applicant()
        self._send(a)
        token = a.access_token
        a.action_offer_revise()
        self.assertEqual(a.offer_state, 'draft')
        self.assertNotEqual(a.access_token, token)
        a.offer_basic = 4500  # editable again
        self._send(a)
        a.with_context(sgc_offer_unlock=True).write({'offer_date': fields.Date.today() - timedelta(days=10),
                                                     'offer_valid_until': fields.Date.today() - timedelta(days=1)})
        self.assertFalse(a._offer_can_sign())
        with self.assertRaises(UserError):
            a.sudo()._offer_accept('Test Candidate', PNG)

    def test_missing_blocks_send(self):
        a = self._applicant(offer_passport_no=False)
        self.assertIn('Passport', a.offer_missing)
        with self.assertRaises(UserError):
            a.action_offer_send()

    def test_uae_limits(self):
        with self.assertRaises(ValidationError):
            self._applicant(offer_probation_months=7)
        with self.assertRaises(ValidationError):
            self._applicant(offer_notice_days=14)
