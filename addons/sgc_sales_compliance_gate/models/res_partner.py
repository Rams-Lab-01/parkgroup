# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Partner-level compliance state.

The computed fields on ``res.partner`` make the state readable, filterable and
reportable without a query, and give the gates a single place to look.
"""

from odoo import _, api, fields, models


class ResPartnerCompliance(models.Model):
    _inherit = 'res.partner'

    # ------------------------------------------------------------------
    # R5 - VAT registration
    # ------------------------------------------------------------------
    sgc_vat_registration = fields.Selection(
        selection=[
            ('not_applicable', 'Not Applicable (individual)'),
            ('registered', 'Registered (valid TRN)'),
            ('unregistered_company', 'Company - no TRN on file'),
            ('invalid_trn', 'Company - invalid TRN'),
        ],
        string='VAT Registration',
        compute='_compute_sgc_compliance_state',
        store=True,
        index=True,
    )
    sgc_vat_trn = fields.Char(
        string='TRN',
        compute='_compute_sgc_compliance_state',
        store=True,
    )
    sgc_vat_trn_valid = fields.Boolean(
        string='TRN Valid',
        compute='_compute_sgc_compliance_state',
        store=True,
    )
    sgc_vat_rate = fields.Float(
        string='VAT Rate',
        compute='_compute_sgc_compliance_state',
        store=True,
        digits=(5, 2),
    )

    # ------------------------------------------------------------------
    # R1 / R2 - KYC, screening, registration
    # ------------------------------------------------------------------
    # The KYC module does not expose an inverse one2many on res.partner, so
    # it is declared here explicitly. It also gives the compliance state a
    # stable field to depend on.
    sgc_kyc_application_ids = fields.One2many(
        'kyc.application',
        'partner_id',
        string='KYC Applications',
        help='Every KYC application filed by this partner.',
    )
    sgc_kyc_state = fields.Selection(
        selection=[
            ('missing', 'No KYC application'),
            ('draft', 'Draft'),
            ('submitted', 'Submitted'),
            ('pending_review', 'Pending Review'),
            ('approved', 'Approved'),
            ('rejected', 'Rejected'),
        ],
        string='KYC State',
        compute='_compute_sgc_compliance_state',
        store=True,
        index=True,
    )
    sgc_screening_state = fields.Selection(
        selection=[
            ('not_screened', 'Not Screened'),
            ('pending', 'Pending Review'),
            ('cleared', 'Cleared'),
            ('false_positive', 'False Positive'),
            ('match', 'Confirmed Match'),
        ],
        string='Screening State',
        compute='_compute_sgc_compliance_state',
        store=True,
        index=True,
    )
    sgc_risk_state = fields.Selection(
        selection=[
            ('not_assessed', 'Not Assessed'),
            ('draft', 'Draft'),
            ('computed', 'Computed'),
            ('reviewed', 'Reviewed'),
            ('approved', 'Approved'),
        ],
        string='Risk State',
        compute='_compute_sgc_compliance_state',
        store=True,
        index=True,
    )
    sgc_registration_state = fields.Selection(
        selection=[
            ('unregistered', 'Not Registered'),
            ('pending', 'Pending'),
            ('registered', 'Registered'),
            ('expired', 'Expired'),
            ('suspended', 'Suspended'),
        ],
        string='Registration State',
        compute='_compute_sgc_compliance_state',
        store=True,
        index=True,
    )
    sgc_is_registered_customer = fields.Boolean(
        string='Registered Customer',
        compute='_compute_sgc_compliance_state',
        store=True,
        index=True,
    )
    sgc_compliance_clear = fields.Boolean(
        string='Compliance Clear',
        compute='_compute_sgc_compliance_state',
        store=True,
        index=True,
        help='True when KYC, screening, risk assessment and customer registration are '
             'all in order. This is the value the sales gates read.',
    )
    sgc_compliance_blockers = fields.Text(
        string='Compliance Blockers',
        compute='_compute_sgc_compliance_state',
        store=True,
    )

    # ------------------------------------------------------------------
    # Freelance agent registration
    # ------------------------------------------------------------------
    sgc_agent_status = fields.Selection(
        selection=[
            ('unregistered', 'Not Registered'),
            ('pending', 'Pending'),
            ('registered', 'Registered'),
            ('expired', 'Expired'),
            ('suspended', 'Suspended'),
        ],
        string='Agent Registration',
        default='unregistered',
        help='Registration state of a freelance agent. A registered agent may '
             'receive commission; an individual agent is never VAT registered.',
    )
    sgc_agent_type = fields.Selection(
        selection=[
            ('freelance', 'Freelance Agent'),
        ],
        string='Agent Type',
        help='Freelance agents are self-employed individuals who refer or bring clients.',
    )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _sgc_has_other_approved_kyc(self, exclude=None):
        """``True`` when another KYC application of this partner is still approved.

        Used before demoting a customer: revoking one application must not
        de-register somebody whose second application is still valid.
        """
        applications = self.env['kyc.application'].sudo().search([
            ('partner_id', 'in', self.ids),
            ('state', '=', 'approved'),
        ])
        if exclude:
            applications -= exclude
        return bool(applications)

    # ------------------------------------------------------------------
    @api.depends(
        'sgc_kyc_application_ids.state',
        'aml_screening_result_ids.state',
        'aml_screening_result_ids.screening_date',
        'aml_risk_assessment_ids.state',
        'aml_risk_assessment_ids.assessment_date',
        'vat',
        'is_company',
        'customer_rank',
        'sgc_broker_status',
        'sgc_agent_status',
    )
    def _compute_sgc_compliance_state(self):
        service = self.env['sgc.compliance.service']
        for partner in self:
            partner.sgc_kyc_state = service.party_kyc_state(partner)
            partner.sgc_screening_state = service.party_screening_state(partner)
            partner.sgc_risk_state = service.party_risk_state(partner)
            partner.sgc_registration_state = service.party_registration_state(partner)
            partner.sgc_is_registered_customer = service.party_is_registered_customer(partner)
            # Blockers and notes together: the field is what a person reads, so
            # a softened KYC has to stay visible even though it no longer blocks.
            partner.sgc_compliance_blockers = '\n'.join(
                service.party_blockers(partner) + service.party_notes(partner))
            partner.sgc_compliance_clear = not service.party_blockers(partner)

            registration = service.party_vat_registration(partner)
            partner.sgc_vat_registration = registration
            trn = (partner.vat or '').strip() if 'vat' in partner._fields else ''
            partner.sgc_vat_trn = trn
            partner.sgc_vat_trn_valid = service._valid_trn(trn)
            partner.sgc_vat_rate = 5.0 if registration == service.VAT_REGISTERED else 0.0
