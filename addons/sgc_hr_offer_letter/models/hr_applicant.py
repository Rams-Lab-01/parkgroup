import hashlib
import uuid
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

HR = 'hr_recruitment.group_hr_recruitment_user'
STATES = [('draft', 'Draft'), ('sent', 'Sent'), ('signed', 'Signed'), ('declined', 'Declined')]
# Terms the candidate signs: frozen once the offer is sent, so the letter cannot change under a signature.
TERMS = {
    'offer_date', 'offer_valid_until', 'offer_passport_no', 'offer_nationality_id', 'offer_start_date',
    'offer_contract_years', 'offer_reporting_to_id', 'offer_work_location', 'offer_working_hours',
    'offer_probation_months', 'offer_basic', 'offer_housing', 'offer_transport', 'offer_other',
    'offer_annual_leave_days', 'offer_air_ticket_years', 'offer_medical', 'offer_other_benefits',
    'offer_notice_days', 'offer_signatory_id', 'offer_signatory_title', 'job_id', 'department_id',
    'partner_name', 'company_id',
}
PAY = {'offer_basic', 'offer_housing', 'offer_transport', 'offer_other'}
MAX_SIGNATURE = 1_500_000  # base64 chars; a drawn signature is ~20-80 KB


class HrApplicant(models.Model):
    _inherit = ['hr.applicant', 'portal.mixin']

    offer_state = fields.Selection(STATES, 'Offer Status', default='draft', copy=False, tracking=True)
    offer_ref = fields.Char('Offer Reference', copy=False, readonly=True)
    offer_date = fields.Date('Offer Date', default=fields.Date.context_today, copy=False)
    offer_valid_until = fields.Date('Accept By', copy=False,
                                    default=lambda s: fields.Date.context_today(s) + timedelta(days=7))
    offer_passport_no = fields.Char('Passport No.', groups=HR, copy=False, compute='_compute_offer_passport',
                                    store=True, readonly=False, compute_sudo=True)
    offer_passport_masked = fields.Char(compute='_compute_offer_passport_masked', groups=HR)
    offer_nationality_id = fields.Many2one('res.country', 'Nationality', compute='_compute_offer_nationality',
                                           store=True, readonly=False)
    offer_start_date = fields.Date('Commencement Date', compute='_compute_offer_start', store=True, readonly=False)
    offer_contract_years = fields.Integer('Contract Term (years)', default=2)
    offer_reporting_to_id = fields.Many2one('hr.employee', 'Reporting To', compute='_compute_offer_reporting_to',
                                            store=True, readonly=False)
    offer_work_location = fields.Char('Place of Work', default='Park Group Offices, Dubai, UAE')
    offer_working_hours = fields.Char(
        'Working Hours',
        default='Monday to Friday and alternate Saturdays; up to 8 hours a day and 48 hours a week')
    offer_probation_months = fields.Integer('Probation (months)', default=6)
    offer_currency_id = fields.Many2one(related='company_id.currency_id', string='Offer Currency')
    offer_basic = fields.Monetary('Basic Salary', currency_field='offer_currency_id', groups=HR)
    offer_housing = fields.Monetary('Housing Allowance', currency_field='offer_currency_id', groups=HR)
    offer_transport = fields.Monetary('Transport Allowance', currency_field='offer_currency_id', groups=HR)
    offer_other = fields.Monetary('Other Allowance', currency_field='offer_currency_id', groups=HR)
    offer_total = fields.Monetary('Total Monthly Gross', currency_field='offer_currency_id',
                                  compute='_compute_offer_total', groups=HR)
    offer_annual_leave_days = fields.Integer('Annual Leave (days)', default=30)
    offer_air_ticket_years = fields.Integer('Air Ticket every (years)', default=2,
                                            help='0 = no air ticket')
    offer_medical = fields.Boolean('Medical Insurance', default=True)
    offer_other_benefits = fields.Text('Other Benefits')
    offer_notice_days = fields.Integer('Notice Period (days)', default=30)
    offer_signatory_id = fields.Many2one('res.users', 'Company Signatory', default=lambda s: s.env.user)
    offer_signatory_title = fields.Char('Signatory Title', compute='_compute_offer_signatory_title', store=True, readonly=False)
    offer_missing = fields.Char('Missing for the Offer', compute='_compute_offer_missing')
    # signature evidence, written only by _offer_accept
    offer_signed_by = fields.Char('Signed By', copy=False, readonly=True)
    offer_signed_on = fields.Datetime('Signed On', copy=False, readonly=True)
    offer_signed_ip = fields.Char('Signed From IP', copy=False, readonly=True, groups=HR)
    offer_signed_agent = fields.Char('Signed With', copy=False, readonly=True, groups=HR)
    offer_signature = fields.Image('Candidate Signature', max_width=600, max_height=200, copy=False,
                                   readonly=True, attachment=True)
    offer_signed_pdf_id = fields.Many2one('ir.attachment', 'Signed Copy', copy=False, readonly=True)
    offer_signed_sha256 = fields.Char('Signed Copy SHA-256', copy=False, readonly=True, groups=HR)
    offer_decline_reason = fields.Text('Decline Reason', copy=False, readonly=True)

    @api.depends('offer_passport_no')
    def _compute_offer_passport_masked(self):
        for rec in self:
            p = (rec.offer_passport_no or '').strip()
            rec.offer_passport_masked = p and ('•' * max(len(p) - 4, 0) + p[-4:])

    @api.depends('offer_basic', 'offer_housing', 'offer_transport', 'offer_other')
    def _compute_offer_total(self):
        for rec in self:
            rec.offer_total = rec.offer_basic + rec.offer_housing + rec.offer_transport + rec.offer_other

    # Fill the offer from where the data already lives: the contact's KYC (nationality, passport), the
    # applicant's availability, the job's hiring manager or the department manager, the signatory's own
    # job title. Only empty fields, only while the offer is a draft. One compute per field: Odoo skips a
    # shared compute for every field of the group when any one of them is given at create.
    def _offer_default(self, field, source):
        for rec in self:
            value = rec[field] or (rec.offer_state == 'draft' and source(rec)) or rec[field]
            rec[field] = value

    @staticmethod
    def _kyc(rec, *names):
        p = rec.partner_id.sudo()
        return next((p[f] for f in names if f in p._fields and p[f]), False)

    @api.depends('partner_id')
    def _compute_offer_nationality(self):
        self._offer_default('offer_nationality_id', lambda r: self._kyc(r, 'x_nationality_id'))

    @api.depends('partner_id')
    def _compute_offer_passport(self):
        self._offer_default('offer_passport_no', lambda r: self._kyc(r, 'x_passport_number', 'sgc_passport_no'))

    @api.depends('availability')
    def _compute_offer_start(self):
        self._offer_default('offer_start_date', lambda r: r.availability)

    @api.depends('job_id', 'department_id')
    def _compute_offer_reporting_to(self):
        self._offer_default('offer_reporting_to_id', lambda r: r.job_id.manager_id or r.department_id.manager_id)

    @api.depends('offer_signatory_id')
    def _compute_offer_signatory_title(self):
        # employee_ids only lists the current company's employee: search across companies
        self._offer_default('offer_signatory_title', lambda r: r.offer_signatory_id and self.env['hr.employee'].sudo()
                            .with_context(active_test=False).search([('user_id', '=', r.offer_signatory_id.id)], limit=1)
                            .job_title)

    def _offer_requirements(self):
        me = self.sudo()
        return [
            (_("Applicant's name"), me.partner_name), (_('Email'), me.email_from), (_('Job position'), me.job_id),
            (_('Department'), me.department_id), (_('Nationality'), me.offer_nationality_id),
            (_('Passport No.'), me.offer_passport_no), (_('Commencement date'), me.offer_start_date),
            (_('Reporting to'), me.offer_reporting_to_id), (_('Basic salary'), me.offer_basic > 0),
            (_('Company signatory'), me.offer_signatory_id), (_('Signatory title'), me.offer_signatory_title),
            (_('Accept-by date'), me.offer_valid_until),
        ]

    @api.depends('partner_name', 'email_from', 'job_id', 'department_id', 'offer_nationality_id', 'offer_passport_no',
                 'offer_start_date', 'offer_reporting_to_id', 'offer_basic', 'offer_signatory_id',
                 'offer_signatory_title', 'offer_valid_until')
    def _compute_offer_missing(self):
        for rec in self:
            rec.offer_missing = ', '.join(label for label, ok in rec._offer_requirements() if not ok)

    def _compute_access_url(self):
        super()._compute_access_url()
        for rec in self:
            rec.access_url = f'/offer/{rec.id}'

    @api.constrains('offer_probation_months', 'offer_notice_days', 'offer_contract_years',
                    'offer_date', 'offer_valid_until', 'offer_basic', 'offer_housing',
                    'offer_transport', 'offer_other')
    def _check_offer_terms(self):
        for rec in self.sudo():
            if not 0 <= rec.offer_probation_months <= 6:
                raise ValidationError(_('UAE law allows a probation period of at most 6 months.'))
            if rec.offer_notice_days and not 30 <= rec.offer_notice_days <= 90:
                raise ValidationError(_('UAE law requires a notice period between 30 and 90 days.'))
            if rec.offer_contract_years < 0:
                raise ValidationError(_('The contract term cannot be negative.'))
            if min(rec.offer_basic, rec.offer_housing, rec.offer_transport, rec.offer_other) < 0:
                raise ValidationError(_('Salary amounts cannot be negative.'))
            if rec.offer_date and rec.offer_valid_until and rec.offer_valid_until < rec.offer_date:
                raise ValidationError(_('The accept-by date cannot be before the offer date.'))

    @api.model_create_multi
    def create(self, vals_list):
        recs = super().create(vals_list)
        recs._offer_sync_proposed()
        return recs

    def _offer_sync_proposed(self):
        for rec in self.sudo():
            if rec.offer_total and rec.salary_proposed != rec.offer_total:
                super(HrApplicant, rec).write({'salary_proposed': rec.offer_total})

    def write(self, vals):
        if TERMS & vals.keys() and not self.env.context.get('sgc_offer_unlock') \
                and any(rec.offer_state in ('sent', 'signed') for rec in self):
            raise UserError(_('This offer has been sent to the candidate. Use "Revise Offer" before changing '
                              'its terms; the link already sent stops working.'))
        res = super().write(vals)
        if PAY & vals.keys():
            self._offer_sync_proposed()
        return res

    # ------------------------------------------------------------------ actions
    def _offer_check_complete(self):
        self.ensure_one()
        me = self.sudo()
        missing = [label for label, ok in self._offer_requirements() if not ok]
        if missing:
            raise UserError(_('Complete the offer before sending it:\n- %s', '\n- '.join(missing)))
        if me.offer_valid_until < fields.Date.context_today(self):
            raise UserError(_('The accept-by date is in the past.'))

    def action_offer_send(self):
        self.ensure_one()
        if self.offer_state not in ('draft', 'sent'):
            raise UserError(_('Revise the offer before sending it again.'))
        self._offer_check_complete()
        if not self.offer_ref:
            self.with_context(sgc_offer_unlock=True).offer_ref = self.env['ir.sequence'].next_by_code('sgc.hr.offer')
        self._portal_ensure_token()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'mail.compose.message',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {
                'default_model': self._name,
                'default_res_ids': self.ids,
                'default_template_id': self.env.ref('sgc_hr_offer_letter.mail_template_offer').id,
                'default_composition_mode': 'comment',
                'default_email_layout_xmlid': 'mail.mail_notification_light',
                'mark_offer_sent': True,
            },
        }

    def message_post(self, **kwargs):
        if self.env.context.get('mark_offer_sent'):
            self.filtered(lambda r: r.offer_state == 'draft').write({'offer_state': 'sent'})
        return super(HrApplicant, self.with_context(mark_offer_sent=False)).message_post(**kwargs)

    def action_offer_preview(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': self.get_portal_url(), 'target': 'new'}

    def action_offer_revise(self):
        for rec in self:
            rec.with_context(sgc_offer_unlock=True).write({
                'offer_state': 'draft', 'offer_signed_by': False, 'offer_signed_on': False,
                'offer_signed_ip': False, 'offer_signed_agent': False, 'offer_signature': False,
                'offer_signed_pdf_id': False, 'offer_signed_sha256': False, 'offer_decline_reason': False,
                'access_token': str(uuid.uuid4()),  # the link already sent stops working
            })
            rec.message_post(body=_('Offer %s reopened for revision. The link sent earlier no longer works; '
                                    'any signed copy stays in the chatter.', rec.offer_ref or ''))

    # ------------------------------------------------------- candidate (portal)
    def _offer_can_sign(self):
        self.ensure_one()
        return self.offer_state == 'sent' and not self._offer_expired()

    def _offer_expired(self):
        self.ensure_one()
        return bool(self.offer_valid_until and self.offer_valid_until < fields.Date.context_today(self))

    def _offer_lock(self):
        """Row lock so two concurrent submissions cannot both sign or both decline."""
        self.env.cr.execute('SELECT 1 FROM hr_applicant WHERE id = %s FOR UPDATE', [self.id])
        self.invalidate_recordset(['offer_state'])
        if self.offer_state != 'sent':
            raise UserError(_('This offer is no longer waiting for a reply.'))
        if self._offer_expired():
            raise UserError(_('This offer expired on %s. Please contact us for a new one.', self.offer_valid_until))

    def _offer_accept(self, name, signature, ip=None, agent=None):
        """Record the candidate's e-signature, freeze the signed PDF, email the candidate a copy.
        Call on a sudo record after the access token was checked."""
        self.ensure_one()
        name = (name or '').strip()[:200]
        if not name:
            raise UserError(_('Type your full name.'))
        if not signature or len(signature) > MAX_SIGNATURE:
            raise UserError(_('The signature is missing or too large.'))
        self._offer_lock()
        self.with_context(sgc_offer_unlock=True).write({
            'offer_state': 'signed', 'offer_signed_by': name, 'offer_signed_on': fields.Datetime.now(),
            'offer_signed_ip': (ip or '')[:64], 'offer_signed_agent': (agent or '')[:250],
            'offer_signature': signature,
        })
        partner = self.partner_id.sudo()
        back = {f: v for f, v in [('x_nationality_id', self.offer_nationality_id.id),
                                  ('x_passport_number', self.offer_passport_no)]
                if f in partner._fields and v and not partner[f]}
        if partner and back:
            partner.write(back)
        self.env.flush_all()
        pdf = self.env['ir.actions.report']._render_qweb_pdf(
            'sgc_hr_offer_letter.action_report_offer_letter', self.ids)[0]
        attachment = self.env['ir.attachment'].create({
            'name': f"{(self.offer_ref or '').replace('/', '-')} - Signed Offer Letter.pdf", 'raw': pdf, 'mimetype': 'application/pdf',
            'res_model': self._name, 'res_id': self.id,
        })
        digest = hashlib.sha256(pdf).hexdigest()
        self.with_context(sgc_offer_unlock=True).write({
            'offer_signed_pdf_id': attachment.id, 'offer_signed_sha256': digest})
        self.message_post(
            body=_('Offer %(ref)s signed online by %(name)s from IP %(ip)s. SHA-256 of the signed copy: %(sha)s',
                   ref=self.offer_ref, name=name, ip=ip or '-', sha=digest),
            attachment_ids=attachment.ids, author_id=self.partner_id.id or None,
            message_type='comment', subtype_xmlid='mail.mt_note')
        self.env.ref('sgc_hr_offer_letter.mail_template_offer_signed').send_mail(
            self.id, email_values={'attachment_ids': [(4, attachment.id)]})
        return attachment

    def _offer_decline(self, reason=None):
        self.ensure_one()
        self._offer_lock()
        reason = (reason or '').strip()[:1000]
        self.with_context(sgc_offer_unlock=True).write({'offer_state': 'declined', 'offer_decline_reason': reason})
        self.message_post(body=_('Offer %(ref)s declined by the candidate. Reason: %(r)s',
                                 ref=self.offer_ref, r=reason or '-'),
                          author_id=self.partner_id.id or None, subtype_xmlid='mail.mt_note')

    # ------------------------------------------------------------ hire
    def create_employee_from_applicant(self):
        for rec in self:
            if rec.offer_state != 'signed':
                raise UserError(_('The candidate must sign the offer letter before the employee is created.'))
        return super().create_employee_from_applicant()

    def _get_employee_create_vals(self):
        vals = super()._get_employee_create_vals()
        me = self.sudo()
        emp = self.env['hr.employee']._fields
        mapping = {
            'passport_id': me.offer_passport_no, 'country_id': me.offer_nationality_id.id,
            'parent_id': me.offer_reporting_to_id.id, 'contract_date_start': me.offer_start_date,
            'contract_date_end': me.offer_start_date and me.offer_contract_years
                and me.offer_start_date + relativedelta(years=me.offer_contract_years, days=-1),
            # hr_payroll_community: wage = basic, hra = housing, travel_allowance = transport
            'trial_date_end': me.offer_start_date and me.offer_probation_months
                and me.offer_start_date + relativedelta(months=me.offer_probation_months, days=-1),
            'contract_type_id': me.job_id.contract_type_id.id, 'private_email': me.email_from,
            'wage': me.offer_basic, 'hra': me.offer_housing, 'travel_allowance': me.offer_transport,
            'other_allowance': me.offer_other,
        }
        vals.update({k: v for k, v in mapping.items() if k in emp and v})
        return vals
