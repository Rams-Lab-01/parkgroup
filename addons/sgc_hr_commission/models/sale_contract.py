from odoo import _, api, fields, models
from odoo.exceptions import UserError

CLOSED_STATES = ('spa_signed', 'certificate_issued', 'in_progress', 'handover')


class SaleContract(models.Model):
    _inherit = 'sale.contract'

    closed_by_id = fields.Many2one(
        'hr.employee', 'Closed By', compute='_compute_closed_by_id', store=True, readonly=False,
        tracking=True, copy=False, index='btree_not_null',
        help='The employee who closed this deal. Filled from the salesperson on the lead. When the SPA is '
             'signed, the commission lines are filled from the HR contracts of this employee and their managers.')
    hr_commission_notice = fields.Char(compute='_compute_hr_commission_notice')

    @api.depends('lead_id.user_id')
    def _compute_closed_by_id(self):
        for contract in self:
            user = contract.sudo().lead_id.user_id
            # not user.employee_ids: that only looks in the current company
            employee = user and self.env['hr.employee'].sudo().search([('user_id', '=', user.id)], limit=1)
            # once signed, a lead that changes hands no longer changes who is paid
            signed = contract.state in CLOSED_STATES and contract.closed_by_id
            contract.closed_by_id = contract.closed_by_id if signed or not employee else employee.id

    @api.depends('closed_by_id', 'state', 'commission_line_ids.from_hr', 'commission_line_ids.role')
    def _compute_hr_commission_notice(self):
        for contract in self:
            contract.hr_commission_notice = contract._hr_commission_problem()

    def _hr_commission_problem(self):
        """Why the employee who closed a signed deal has no line from HR, or False."""
        self.ensure_one()
        lines = self.commission_line_ids
        if self.state not in CLOSED_STATES or lines.filtered('from_hr') or self._hand_made_rm_line():
            return False
        employee = self.sudo().closed_by_id
        if not employee:
            return _('Choose who closed this deal in Closed By, then press Fill from HR Contracts.')
        if not employee.work_contact_id:
            return _('%s has no work contact, so no commission line can be made. Ask HR to add one.', employee.name)
        if not self._hr_commission_terms(employee):
            return _('The HR contract of %s gives no commission, so no line was made.', employee.name)
        return _('Press Fill from HR Contracts to add the commission of %s.', employee.name)

    def _hand_made_rm_line(self):
        return self.commission_line_ids.filtered(
            lambda l: l.category == 'internal' and l.role == 'manager' and not l.from_hr and l.state != 'cancelled')

    def _hr_commission_terms(self, employee):
        """Commission line values for ``employee`` on this deal, from the HR
        contract in force on the day the SPA was signed. {} when not entitled."""
        self.ensure_one()
        closer, employee = self.sudo().closed_by_id, employee.sudo()
        date = self.spa_signed_date or fields.Date.context_today(self)
        version = employee._get_version(date)
        leads_closer = employee in self._managers_of(closer)
        rate = version.commission_team_rate if leads_closer else version.commission_rate
        if not version.commission_eligible or not rate:
            return {}
        return {
            'category': 'internal', 'computation_type': 'property_price', 'commission_percentage': rate,
            'hr_version_id': version.id, 'role': 'custom' if leads_closer else 'manager',
            'custom_role_name': (employee.job_title or _('Team Leader')) if leads_closer else False,
        }

    @api.model
    def _managers_of(self, employee):
        # ponytail: today's reporting line, not the one on the signing date
        managers, boss = employee.browse(), employee.parent_id
        while boss and boss not in managers | employee:
            managers |= boss
            boss = boss.parent_id
        return managers

    def action_fill_commission_from_hr(self):
        self.check_access('write')
        for contract in self:
            if contract.state not in CLOSED_STATES:
                raise UserError(_('Staff commission is filled in when the SPA is signed.'))
            contract._fill_commission_from_hr()
        return True

    def _fill_commission_from_hr(self):
        """Add or refresh the employee lines of a signed deal.

        Approved, billed and overridden lines are never touched, and a
        relationship manager line typed by hand is never paid twice.
        """
        for contract in self.sudo():
            closer = contract.closed_by_id
            owed = {}
            for employee in closer | self._managers_of(closer):
                terms = contract._hr_commission_terms(employee)
                if not terms or not employee.work_contact_id:
                    continue
                if employee == closer and contract._hand_made_rm_line():
                    continue
                owed[employee.work_contact_id] = terms
            lines = contract.commission_line_ids.filtered(lambda l: l.state != 'cancelled')
            refreshable = lines.filtered(
                lambda l: l.from_hr and l.state == 'draft' and not l.bill_id and not l.hr_override_reason)
            gone = refreshable.filtered(lambda l: l.hr_generated and l.partner_id not in owed)
            if gone:
                with gone._audited(_('No longer due under the HR contracts')):
                    gone.unlink()
                lines -= gone
                refreshable -= gone
            done = []
            for partner, terms in owed.items():
                line = lines.filtered(lambda l: l.partner_id == partner)
                if not line:
                    line.create(dict(terms, contract_id=contract.id, partner_id=partner.id, from_hr=True,
                                     hr_generated=True, currency_id=contract.currency_id.id))
                elif line[0] in refreshable and line[0].commission_percentage != terms['commission_percentage']:
                    with line[0]._audited(_('Rate refreshed from the HR contract')):
                        line[0].write(terms)
                else:
                    continue
                done.append('%s %.2f%%' % (partner.name, terms['commission_percentage']))
            problem = contract._hr_commission_problem()
            if done:
                contract.message_post(body=_('Staff commission filled from HR contracts: %s.', ', '.join(done)))
            elif problem:
                contract.message_post(body=problem)

    @api.model_create_multi
    def create(self, vals_list):
        contracts = super().create(vals_list)
        contracts.filtered(lambda c: c.state in CLOSED_STATES)._fill_commission_from_hr()
        return contracts

    def write(self, vals):
        open_before = self.filtered(lambda c: c.state not in CLOSED_STATES)
        if 'closed_by_id' in vals and not self.env['property.commission.line']._can_override_hr():
            if (self - open_before).filtered(
                    lambda c: c.closed_by_id and c.closed_by_id.id != vals['closed_by_id']):
                raise UserError(_(
                    'Closed By decides who is paid commission, so after signing only the Finance Manager, '
                    'the GCFO or the CEO can change it.'))
        res = super().write(vals)
        if 'state' in vals:
            open_before.filtered(lambda c: c.state in CLOSED_STATES)._fill_commission_from_hr()
        return res
