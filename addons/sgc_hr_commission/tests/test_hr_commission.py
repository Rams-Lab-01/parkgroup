from datetime import date

from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.addons.sgc_offplan_rental_property_management.services.sgc_audit_internal_service import (
    SgcAuditInternalService)


@tagged('post_install', '-at_install')
class TestHrCommission(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['sgc.compliance.service']._set_mode('off')
        # strictest case: the suite refuses a rate change or a delete without an audited reason
        cls.env['ir.config_parameter'].set_param('sgc_audit.enforcement_enabled', 'True')
        cls.sales = new_test_user(cls.env, 'comm_sales', 'base.group_user')
        cls.approver = new_test_user(
            cls.env, 'comm_gcfo', 'base.group_user,sgc_sales_compliance_gate.group_override_gcfo')
        # the suite only grants its own groups with an audited reason
        rental = cls.env.ref('sgc_offplan_rental_property_management.property_rental_manager')
        service = SgcAuditInternalService(cls.env)
        for user in cls.sales | cls.approver:
            service.register_reason('res.users', user.id, 'Commission test users')
            service.guard_begin('res.users', user.id)
            user.group_ids = [(4, rental.id)]
            service.guard_end('res.users', user.id)
        Employee = cls.env['hr.employee']
        cls.head = Employee.create({'name': 'Test Head', 'job_title': 'Head of Sales',
                                    'commission_eligible': True, 'commission_team_rate': 0.3})
        cls.lead = Employee.create({'name': 'Test Leader', 'parent_id': cls.head.id})  # not eligible
        cls.rm = Employee.create({'name': 'Test RM', 'parent_id': cls.lead.id, 'user_id': cls.sales.id,
                                  'date_version': date(2026, 1, 1),
                                  'commission_eligible': True, 'commission_rate': 0.5})
        project = cls.env['property.project'].create({'name': 'Comm Tower', 'company_id': cls.env.company.id})
        cls.units = cls.env['property.details'].create([
            {'name': 'Comm %d' % i, 'project_id': project.id, 'company_id': cls.env.company.id} for i in range(3)])
        cls.buyer = cls.env['res.partner'].create({'name': 'Comm Buyer'})

    def _deal(self, unit=0, **vals):
        lead = self.env['crm.lead'].create({'name': 'Comm lead', 'type': 'opportunity', 'user_id': self.sales.id})
        return self.env['sale.contract'].create(dict({
            'property_id': self.units[unit].id, 'buyer_id': self.buyer.id, 'sale_price': 1000000,
            'company_id': self.env.company.id, 'lead_id': lead.id}, **vals))

    def _sign(self, deal, day=date(2026, 12, 1)):
        deal.write({'state': 'spa_signed', 'spa_signed_date': day})
        return deal.commission_line_ids

    def test_signing_fills_lines(self):
        deal = self._deal()
        self.assertEqual(deal.closed_by_id, self.rm)          # from the lead's salesperson
        self.assertFalse(deal.commission_line_ids)            # nothing before signing
        lines = self._sign(deal)
        amounts = {l.partner_id: (l.commission_percentage, l.commission_amount, l.state) for l in lines}
        self.assertEqual(amounts, {
            self.rm.work_contact_id: (0.5, 5000, 'draft'),
            self.head.work_contact_id: (0.3, 3000, 'draft')})  # two levels up; the leader has no commission
        deal.action_fill_commission_from_hr()                  # pressing again adds nothing
        self.assertEqual(len(deal.commission_line_ids), 2)
        self.rm.commission_rate = 0.6                          # HR corrects the contract, then refresh
        self.head.commission_eligible = False
        deal.with_user(self.sales).action_fill_commission_from_hr()
        self.assertEqual(deal.commission_line_ids.mapped('commission_percentage'), [0.6])

    def test_rate_of_the_signing_day(self):
        self.rm.create_version({'date_version': date(2026, 6, 1), 'commission_rate': 0.75})
        own = lambda lines: lines.filtered(lambda l: l.partner_id == self.rm.work_contact_id).commission_percentage
        self.assertEqual(own(self._sign(self._deal(0), date(2026, 5, 31))), 0.5)
        self.assertEqual(own(self._sign(self._deal(1), date(2026, 6, 1))), 0.75)

    def test_hand_edit_needs_approver_and_reason(self):
        deal = self._deal()
        line = self._sign(deal).filtered(lambda l: l.partner_id == self.rm.work_contact_id)
        as_sales, as_gcfo = line.with_user(self.sales), line.with_user(self.approver)
        for vals in ({'commission_percentage': 2}, {'from_hr': False}, {'computation_type': 'fixed_amount'},
                     {'hr_override_reason': 'me'}, {'commission_percentage': 2, 'hr_override_reason': 'me'}):
            with self.assertRaises(UserError):
                as_sales.write(vals)
        with self.assertRaises(UserError):
            as_sales.unlink()
        as_sales.write({'partner_id': line.partner_id.id, 'notes': 'unchanged values and notes are fine'})
        with self.assertRaises(UserError):
            as_gcfo.commission_percentage = 1
        as_gcfo.write({'commission_percentage': 1, 'hr_override_reason': 'Shared deal'})
        self.assertEqual(line.commission_amount, 10000)
        self.assertIn('Shared deal', ''.join(deal.message_ids.mapped('body')))
        event = self.env['sgc.critical.audit.event'].sudo().search(
            [('model', '=', line._name), ('res_id', '=', line.id), ('tier', '=', '1')], limit=1, order='id desc')
        self.assertEqual(event.reason, 'Shared deal')
        deal.action_fill_commission_from_hr()
        self.assertEqual(line.commission_percentage, 1)        # an approved exception survives a refresh
        with self.assertRaises(UserError):
            deal.with_user(self.sales).closed_by_id = self.head

    def test_typed_employee_line_gets_hr_rate(self):
        deal = self._deal(closed_by_id=self.head.id, lead_id=False)
        Line = self.env['property.commission.line'].with_user(self.sales)
        vals = {'contract_id': deal.id, 'partner_id': self.rm.work_contact_id.id, 'commission_percentage': 9}
        self.assertEqual(Line.create(vals).commission_percentage, 0.5)
        with self.assertRaises(UserError):                     # the leader's contract gives no commission
            Line.create(dict(vals, partner_id=self.lead.work_contact_id.id))
        outsider = Line.create(dict(vals, partner_id=self.buyer.id, category='external', role='broker'))
        self.assertEqual(outsider.commission_percentage, 9)    # outside brokers are not touched
        with self.assertRaises(UserError):                     # nor can one be turned into an employee line
            outsider.partner_id = self.lead.work_contact_id

    def test_old_hand_made_line_is_not_paid_twice(self):
        deal = self._deal()
        self.env['property.commission.line'].create({
            'contract_id': deal.id, 'partner_id': self.buyer.id, 'role': 'manager', 'commission_percentage': 0.5})
        self.assertEqual(self._sign(deal).filtered('from_hr').partner_id, self.head.work_contact_id)

    def test_no_closer_or_not_eligible(self):
        deal = self._deal(lead_id=False)
        self.assertFalse(self._sign(deal))
        self.assertIn('Closed By', deal.hr_commission_notice)
        self.rm.commission_eligible = False
        self.head.commission_eligible = False
        deal = self._deal(1)
        self.assertFalse(self._sign(deal))
        self.assertIn('no commission', deal.hr_commission_notice)
        with self.assertRaises(ValidationError):
            self.lead.commission_eligible = True               # eligible but no rate
