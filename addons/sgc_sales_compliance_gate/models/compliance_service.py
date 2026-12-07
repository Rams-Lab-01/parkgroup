# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""``sgc.compliance.service`` - the single source of truth for the sales gates.

Every rule in this module answers the same three questions for a given party:
what is its KYC state, what is its screening state, and is it registered?
The answers are then combined into a single "is this party clear?" boolean and
a list of human-readable blockers.

The service never assumes a field exists. The tenant runs
``sgc_offplan_rental_property_management`` 19.0.2.104 while the source tree
carries 19.0.2.82, and the two do not have the same contract fields, so every
optional field is read through :meth:`_opt` and simply contributes nothing when
it is absent.
"""

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class SgcComplianceService(models.AbstractModel):
    _name = 'sgc.compliance.service'
    _description = 'Sales compliance service'

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------
    PARAM_MODE = 'sgc_sales_compliance_gate.enforcement_mode'
    MODE_OFF = 'off'
    MODE_SHADOW = 'shadow'
    MODE_ENFORCE = 'enforce'

    @api.model
    def _mode(self):
        """The current enforcement mode: ``off`` | ``shadow`` | ``enforce``."""
        mode = self.env['ir.config_parameter'].sudo().get_param(self.PARAM_MODE)
        return mode if mode in (self.MODE_OFF, self.MODE_SHADOW, self.MODE_ENFORCE) else self.MODE_OFF

    @api.model
    def _set_param(self, key, value):
        """Write a system parameter and make it visible immediately.

        ``ir.config_parameter._get_param`` is an ``ormcache`` on the *stable*
        tier, so a plain ``set_param`` would leave the previous value cached
        and the gate would keep using it until the next registry reload. The
        stable tier has to be cleared explicitly.
        """
        self.env['ir.config_parameter'].sudo().set_param(key, value)
        self.env.registry.clear_cache('stable')

    @api.model
    def _set_mode(self, mode):
        if mode not in (self.MODE_OFF, self.MODE_SHADOW, self.MODE_ENFORCE):
            raise UserError(_('Unknown enforcement mode: %s') % mode)
        self._set_param(self.PARAM_MODE, mode)

    # ------------------------------------------------------------------
    # Per-gate switches
    # ------------------------------------------------------------------
    PARAM_GATE_PREFIX = 'sgc_sales_compliance_gate.'

    #: A gate that is switched off never blocks. The default is on, so a fresh
    #: install behaves as designed and the switch only has to be used to relax it.
    GATE_DEFAULTS = {
        'gate_kyc_accepted': True,
        'gate_kyc_screening': True,
        'gate_kyc_risk': True,
        'gate_kyc_customer': True,
        'gate_spa_kyc': True,
        'gate_commission_kyc': True,
        'gate_commission_collection': True,
        'gate_commission_vat': True,
        'gate_payment_bank_rec': True,
    }

    @api.model
    def _gate(self, name):
        """Is this individual gate switched on?"""
        default = self.GATE_DEFAULTS.get(name, True)
        raw = self.env['ir.config_parameter'].sudo().get_param(self.PARAM_GATE_PREFIX + name)
        if raw is None:
            return default
        return raw not in ('0', 'false', 'False', '')

    @api.model
    def _set_gate(self, name, value):
        self._set_param(self.PARAM_GATE_PREFIX + name, '1' if value else '0')

    @api.model
    def _gate_status(self):
        """Every switch, for the settings screen and for the report."""
        return {name: self._gate(name) for name in sorted(self.GATE_DEFAULTS)}

    @api.model
    def refresh_compliance_states(self):
        """Recompute the stored compliance states.

        The switches live in ``ir.config_parameter``, which a stored computed
        field cannot depend on, so changing a switch would leave every stored
        state showing the old answer.

        The values are therefore recomputed explicitly rather than left to the
        ORM's trigger propagation: a stored computed field whose dependency
        changed outside the ORM does not reliably re-trigger, and the trigger
        keys for a related field (``x_ids.state``) cannot be addressed by
        ``modified()`` at all.

        Writing the field is not an option either. A computed field without an
        inverse is not writable, so the write is either refused or silently
        dropped, and the stored value keeps the answer it had. The supported
        way to schedule the recomputation of a stored computed field is
        ``Environment.add_to_compute``, followed by a flush: the compute
        method then runs again and the new answer is stored.
        """
        self._sgc_refresh_states('res.partner', 'sgc_compliance_clear')
        self._sgc_refresh_states('sale.contract', 'sgc_compliance_clear')
        self._sgc_refresh_states('property.commission.line', 'sgc_is_eligible')
        self.env.flush_all()
        return True

    @api.model
    def _sgc_refresh_states(self, model_name, field_name):
        """Force the compliance state of every record of ``model_name`` to be recomputed.

        A stored computed field is scheduled for recomputation through
        ``add_to_compute``. A field that is not stored is recomputed whenever
        it is read, so for that one only the cached value has to be dropped.
        """
        model = self.env[model_name]
        records = model.sudo().search([])
        if not records:
            return False
        field = model._fields.get(field_name)
        if field is None or not field.compute:
            return False
        if field.store:
            self.env.add_to_compute(field, records)
        else:
            records.invalidate_recordset([field_name])
        return True

    # ------------------------------------------------------------------
    # KYC acceptance, and the softened mode
    # ------------------------------------------------------------------
    #: A KYC application that has been submitted but not yet approved.
    KYC_IN_FLIGHT = ('submitted', 'pending_review')

    @api.model
    def kyc_is_sufficient(self, partner):
        """Is this party's KYC good enough to transact?

        Strictly: an approved application. While ``gate_kyc_accepted`` is
        switched off, a merely submitted one also counts - that is the softened
        mode used while a flow is being rolled out.
        """
        if not partner:
            return False
        state = self.party_kyc_state(partner)
        if state == self.KYC_APPROVED:
            return True
        if not self._gate('gate_kyc_accepted'):
            return state in self.KYC_IN_FLIGHT
        return False

    # ------------------------------------------------------------------
    # Small helpers
    # ------------------------------------------------------------------
    @api.model
    def _opt(self, record, field_name, default=False):
        """Read a field that may not exist on this version of the model."""
        if not record or field_name not in record._fields:
            return default
        return record[field_name] or default

    @api.model
    def _has_field(self, record, field_name):
        return bool(record) and field_name in record._fields

    # ------------------------------------------------------------------
    # Party state
    # ------------------------------------------------------------------
    KYC_MISSING = 'missing'
    KYC_DRAFT = 'draft'
    KYC_SUBMITTED = 'submitted'
    KYC_PENDING_REVIEW = 'pending_review'
    KYC_APPROVED = 'approved'
    KYC_REJECTED = 'rejected'

    @api.model
    def _kyc_applications(self, partner):
        """Every KYC application filed by this partner, newest first."""
        if not partner:
            return self.env['kyc.application']
        return self.env['kyc.application'].sudo().search(
            [('partner_id', '=', partner.id)], order='id desc'
        )

    @api.model
    def party_kyc_state(self, partner):
        """``approved`` only when an application has actually been approved."""
        if not partner:
            return self.KYC_MISSING
        applications = self._kyc_applications(partner)
        if not applications:
            return self.KYC_MISSING
        states = set(applications.mapped('state'))
        if self.KYC_APPROVED in states:
            return self.KYC_APPROVED
        if self.KYC_REJECTED in states:
            return self.KYC_REJECTED
        if self.KYC_PENDING_REVIEW in states:
            return self.KYC_PENDING_REVIEW
        if self.KYC_SUBMITTED in states:
            return self.KYC_SUBMITTED
        return self.KYC_DRAFT

    SCREEN_NOT_SCREENED = 'not_screened'
    SCREEN_PENDING = 'pending'
    SCREEN_CLEARED = 'cleared'
    SCREEN_FALSE_POSITIVE = 'false_positive'
    SCREEN_MATCH = 'match'

    @api.model
    def party_screening_state(self, partner):
        """The screening outcome that counts for this party.

        The **most recent** result decides: a reviewer who clears a pending
        match, or confirms a false positive, moves the party on. An older
        ``match`` therefore does not block a later ``cleared``.
        """
        if not partner:
            return self.SCREEN_NOT_SCREENED
        result = self.env['aml.screening.result'].sudo().search(
            [('partner_id', '=', partner.id)], order='screening_date desc, id desc', limit=1
        )
        if not result:
            return self.SCREEN_NOT_SCREENED
        return result.state or self.SCREEN_NOT_SCREENED

    RISK_NOT_ASSESSED = 'not_assessed'
    RISK_APPROVED = 'approved'

    @api.model
    def party_risk_state(self, partner):
        """``approved`` when the latest risk assessment is approved or overridden."""
        if not partner:
            return self.RISK_NOT_ASSESSED
        assessment = self.env['aml.risk.assessment'].sudo().search(
            [('partner_id', '=', partner.id)], order='assessment_date desc, id desc', limit=1
        )
        if not assessment:
            return self.RISK_NOT_ASSESSED
        if assessment.state in ('approved', 'overridden'):
            return self.RISK_APPROVED
        return assessment.state or self.RISK_NOT_ASSESSED

    REG_UNREGISTERED = 'unregistered'
    REG_PENDING = 'pending'
    REG_REGISTERED = 'registered'
    REG_EXPIRED = 'expired'
    REG_SUSPENDED = 'suspended'

    @api.model
    def party_registration_state(self, partner):
        """Broker / agent registration state.

        Brokers carry ``sgc_broker_status``; freelance agents carry
        ``sgc_agent_status``. Either being ``registered`` is enough - the two
        are alternative paths to the same permission.

        Both fields default to a non-empty value (``unregistered``), so the
        two are read together and the strongest status wins. Reading them in
        order would make every broker look unregistered, because the agent
        status defaults to ``unregistered`` and would always be found first.

        A registration whose agreement or trade licence has lapsed is reported
        as expired even when the stored status still says registered.
        """
        if not partner:
            return self.REG_UNREGISTERED
        statuses = []
        for field_name in ('sgc_agent_status', 'sgc_broker_status'):
            value = self._opt(partner, field_name)
            if value:
                statuses.append(value)
        if not statuses:
            return self.REG_UNREGISTERED
        # the most advanced status present wins
        for candidate in (self.REG_REGISTERED, self.REG_PENDING, self.REG_SUSPENDED,
                          self.REG_EXPIRED, self.REG_UNREGISTERED):
            if candidate in statuses:
                status = candidate
                break
        if status == self.REG_REGISTERED and self._registration_expired(partner):
            return self.REG_EXPIRED
        return status

    @api.model
    def _registration_expired(self, partner):
        """``True`` when the broker agreement or the trade licence has lapsed."""
        today = fields.Date.context_today(self)
        for field_name in ('sgc_agreement_expiry', 'sgc_trade_license_expiry', 'sgc_regulator_expiry'):
            expiry = self._opt(partner, field_name)
            if expiry and expiry < today:
                return True
        return False

    @api.model
    def party_is_registered_customer(self, partner):
        """A party is a customer only once their KYC was accepted.

        "Accepted" follows the softened mode: while ``gate_kyc_accepted`` is
        switched off, a merely submitted KYC is enough, so the customer rule
        stays consistent with the KYC rule instead of quietly re-blocking
        what the softening was meant to let through.
        """
        if not partner:
            return False
        if not self.kyc_is_sufficient(partner):
            return False
        return bool(self._opt(partner, 'customer_rank', 0)) or bool(
            self._opt(partner, 'is_registered_customer')
        )

    @api.model
    def party_blockers(self, partner):
        """Every reason this party is not yet clear, in plain language.

        Only things that actually *block* are returned. Advisory remarks live in
        :meth:`party_notes`.
        """
        blockers = []
        if not partner:
            return [_('No party selected.')]

        name = partner.display_name

        # --- KYC acceptance (softened while gate_kyc_accepted is off)
        if not self.kyc_is_sufficient(partner):
            state = self.party_kyc_state(partner)
            if self._gate('gate_kyc_accepted'):
                blockers.append(_('KYC is not approved (currently: %s).') % (state or '-'))
            else:
                blockers.append(_('KYC has not been submitted (currently: %s).') % (state or '-'))

        # --- screening
        if self._gate('gate_kyc_screening'):
            screening_state = self.party_screening_state(partner)
            if screening_state == self.SCREEN_MATCH:
                blockers.append(_('Sanctions screening returned a confirmed match.'))
            elif screening_state == self.SCREEN_PENDING:
                blockers.append(_('Sanctions screening result is still pending review.'))
            elif screening_state == self.SCREEN_NOT_SCREENED:
                blockers.append(_('Sanctions screening has not been carried out.'))
            if self._opt(partner, 'aml_sanctions_match'):
                blockers.append(_('Partner is flagged as a sanctions match.'))

        # --- risk assessment
        if self._gate('gate_kyc_risk') and self.party_risk_state(partner) != self.RISK_APPROVED:
            blockers.append(_('AML risk assessment is not approved.'))

        # --- registered customer
        if self._gate('gate_kyc_customer') and not self.party_is_registered_customer(partner):
            blockers.append(_('%s is not registered as a customer yet.') % name)

        return blockers

    @api.model
    def party_notes(self, partner):
        """Remarks that are worth knowing but do not block anything.

        The softened KYC mode is the main one: the party may transact, but the
        KYC has not actually been approved, and that should stay visible.
        """
        notes = []
        if not partner:
            return notes
        state = self.party_kyc_state(partner)
        if state in self.KYC_IN_FLIGHT and not self._gate('gate_kyc_accepted'):
            notes.append(_('KYC is submitted but not approved - accepted for now (softened).'))
        if self._gate('gate_kyc_screening') and self.party_screening_state(partner) == self.SCREEN_PENDING:
            notes.append(_('Sanctions screening is still pending review.'))
        if self._gate('gate_kyc_risk') and self.party_risk_state(partner) not in (self.RISK_APPROVED, self.RISK_NOT_ASSESSED):
            notes.append(_('AML risk assessment is %s.') % (self.party_risk_state(partner) or '-'))
        return notes

    @api.model
    def party_is_clear(self, partner):
        """``True`` when nothing blocks this party."""
        return not self.party_blockers(partner)

    # ------------------------------------------------------------------
    # Contract state
    # ------------------------------------------------------------------
    @api.model
    def contract_buyers(self, contract):
        """The main buyer and, when there is one, the joint buyer.

        Spine-agnostic: the installed ``sgc_property_eoi_workflow`` carries the
        joint buyer on the contract, the local ``sgc_property_eoi`` rewrite
        carries it on the EOI record, and a plain contract carries neither.
        """
        Partner = self.env['res.partner']
        if not contract:
            return Partner.browse()
        buyer = self._opt(contract, 'buyer_id') or Partner.browse()
        joint = Partner.browse()
        if self._has_field(contract, 'joint_buyer_id'):
            joint = self._opt(contract, 'joint_buyer_id') or Partner.browse()
        elif self._has_field(contract, 'eoi_id'):
            eoi = self._opt(contract, 'eoi_id')
            if eoi and self._has_field(eoi, 'joint_partner_id'):
                joint = self._opt(eoi, 'joint_partner_id') or Partner.browse()
        if not buyer and self._has_field(contract, 'eoi_id'):
            eoi = self._opt(contract, 'eoi_id')
            if eoi and self._has_field(eoi, 'partner_id'):
                buyer = self._opt(eoi, 'partner_id') or Partner.browse()
        return buyer | joint

    @api.model
    def contract_buyer_labels(self, contract):
        """``[(partner, role_label), ...]`` so the UI can say *which* buyer."""
        labels = []
        for partner in self.contract_buyers(contract):
            if self._has_field(contract, 'joint_buyer_id') and self._opt(contract, 'joint_buyer_id') == partner:
                labels.append((partner, _('Joint buyer')))
            elif self._has_field(contract, 'eoi_id'):
                eoi = self._opt(contract, 'eoi_id')
                if eoi and self._has_field(eoi, 'joint_partner_id') and self._opt(eoi, 'joint_partner_id') == partner:
                    labels.append((partner, _('Joint buyer')))
                else:
                    labels.append((partner, _('Buyer')))
            else:
                labels.append((partner, _('Buyer')))
        return labels

    SPA_SIGNED_STATES = ('spa_signed', 'signed')

    @api.model
    def contract_is_spa_signed(self, contract):
        """``True`` once the SPA has been signed, on either spine."""
        if not contract:
            return False
        if contract.state in self.SPA_SIGNED_STATES:
            return True
        for field_name in ('spa_signed_date', 'spa_signed_on', 'signed_date'):
            if self._has_field(contract, field_name) and self._opt(contract, field_name):
                return True
        return False

    @api.model
    def contract_proven_collection_pct(self, contract):
        """The percentage of the sale price that is *proven* collected.

        A collection counts only when the money is in a posted, non-draft
        inbound payment that is either matched to a bank statement line or
        otherwise reconciled - and only when that payment settles an invoice
        belonging to this contract's payment plan.
        """
        if not contract:
            return 0.0
        sale_price = self._opt(contract, 'sale_price', 0.0) or 0.0
        if not sale_price:
            return 0.0
        installments = self._opt(contract, 'installment_ids') or self.env['sale.contract.installment']
        invoices = installments.mapped('invoice_id')
        if not invoices:
            return 0.0
        payments = self.env['account.payment'].sudo().search([
            ('reconciled_invoice_ids', 'in', invoices.ids),
            ('payment_type', '=', 'inbound'),
            ('state', '=', 'paid'),
        ])
        total = 0.0
        for payment in payments:
            statement_lines = self._opt(payment, 'reconciled_statement_line_ids') or self.env['account.bank.statement.line']
            if statement_lines or self._opt(payment, 'is_reconciled'):
                total += payment.amount
        return (total / sale_price) * 100.0

    @api.model
    def contract_collection_threshold(self):
        """The standard collection threshold, in percent."""
        raw = self.env['ir.config_parameter'].sudo().get_param(
            'sgc_offplan_rental_property_management.commission_eligibility_sale_pct', 20.0
        )
        try:
            return float(raw)
        except (TypeError, ValueError):
            return 20.0

    # ------------------------------------------------------------------
    # Gate results
    # ------------------------------------------------------------------
    @api.model
    def _result(self, ok, blockers=None, context=None):
        return {
            'ok': bool(ok),
            'blockers': list(blockers or []),
            'context': context or {},
        }

    @api.model
    def check_contract_creation(self, contract):
        """R1 - a contract may only exist when every buyer is KYC-cleared."""
        blockers = []
        for partner, role in self.contract_buyer_labels(contract):
            for blocker in self.party_blockers(partner):
                blockers.append('%s: %s' % (role, blocker))
        return self._result(not blockers, blockers, {'buyers': self.contract_buyers(contract).ids})

    @api.model
    def check_spa_issuance(self, contract):
        """R2 - the SPA may only be issued when KYC and screening are processed.

        Switched off by ``gate_spa_kyc``, in which case the gate reports nothing
        and the SPA may be issued - the softened mode for a rollout.
        """
        blockers = []
        if not self._gate('gate_spa_kyc'):
            return self._result(True, blockers)
        for partner, role in self.contract_buyer_labels(contract):
            for blocker in self.party_blockers(partner):
                blockers.append('%s: %s' % (role, blocker))
            if self.party_risk_state(partner) != self.RISK_APPROVED:
                blockers.append('%s: %s' % (role, _('AML risk assessment is not approved.')))
            if self._opt(partner, 'aml_requires_edd'):
                edd = self.env['aml.edd.workflow'].sudo().search(
                    [('partner_id', '=', partner.id), ('state', '=', 'completed')], limit=1
                )
                if not edd:
                    blockers.append('%s: %s' % (role, _('Enhanced due diligence is required but not completed.')))
        return self._result(not blockers, blockers)

    @api.model
    def check_commission(self, line):
        """R3 - the six conditions a commission line must meet before billing."""
        blockers = []
        contract = self._opt(line, 'contract_id')
        beneficiary = self._opt(line, 'partner_id')

        if not self.contract_is_spa_signed(contract):
            blockers.append(_('The sale is not SPA signed.'))

        if contract:
            if self._gate('gate_commission_collection'):
                threshold = self.contract_collection_threshold()
                proven = self.contract_proven_collection_pct(contract)
                if proven < threshold:
                    blockers.append(_(
                        'Only %.1f%% of the sale price is proven collected; %.0f%% is required.'
                    ) % (proven, threshold))
            if self._gate('gate_commission_kyc'):
                for blocker in self.party_blockers(self._opt(contract, 'buyer_id')):
                    blockers.append(_('Customer: %s') % blocker)

        if self._gate('gate_commission_kyc'):
            registration = self.party_registration_state(beneficiary)
            if registration != self.REG_REGISTERED:
                blockers.append(_('The beneficiary is not a validly registered agent (currently: %s).') % registration)
            for blocker in self.party_blockers(beneficiary):
                blockers.append(_('Agent: %s') % blocker)

        return self._result(not blockers, blockers, {
            'contract_id': contract.id if contract else False,
            'partner_id': beneficiary.id if beneficiary else False,
        })

    # ------------------------------------------------------------------
    # VAT (R5)
    # ------------------------------------------------------------------
    VAT_NOT_APPLICABLE = 'not_applicable'
    VAT_REGISTERED = 'registered'
    VAT_UNREGISTERED_COMPANY = 'unregistered_company'
    VAT_INVALID_TRN = 'invalid_trn'

    TRN_REGEX = r'^[13][0-9]{14}$'

    @api.model
    def _valid_trn(self, trn):
        """Structural TRN check only.

        The FTA publishes no checksum for the 15-digit TRN and its verification
        service is captcha-protected, so no check digit is implemented and no
        lookup is attempted. Rejecting a genuine TRN would be worse than
        accepting an invalid one.
        """
        import re
        return bool(trn) and bool(re.match(self.TRN_REGEX, (trn or '').strip()))

    @api.model
    def party_vat_registration(self, partner):
        """``registered`` | ``unregistered_company`` | ``invalid_trn`` | ``not_applicable``."""
        if not partner:
            return self.VAT_NOT_APPLICABLE
        if not partner.is_company:
            # An individual - a freelance agent - is outside the scope of VAT.
            return self.VAT_NOT_APPLICABLE
        trn = (self._opt(partner, 'vat') or '').strip()
        if not trn:
            return self.VAT_UNREGISTERED_COMPANY
        return self.VAT_REGISTERED if self._valid_trn(trn) else self.VAT_INVALID_TRN

    @api.model
    def party_vat_rate(self, partner):
        return 5.0 if self.party_vat_registration(partner) == self.VAT_REGISTERED else 0.0

    @api.model
    def _tax_amount(self, tax):
        """The numeric amount of a tax.

        Odoo 19 stores the amount per fiscal year, so the value may come back
        as a number or as a mapping.
        """
        amount = getattr(tax, 'amount', None)
        if isinstance(amount, dict):
            values = [v for v in amount.values() if isinstance(v, (int, float))]
            amount = values[0] if values else 0.0
        if isinstance(amount, str):
            try:
                amount = float(amount.replace('%', '').strip())
            except ValueError:
                amount = 0.0
        try:
            return float(amount or 0.0)
        except (TypeError, ValueError):
            return 0.0

    @api.model
    def _vat_tax_for_company(self, company):
        """The 5% purchase tax of the company the commission belongs to.

        A commission bill is a vendor bill, so the tax is a *purchase* tax.
        The estate keeps several purchase taxes per company, so the one that
        actually is 5% is picked explicitly rather than by luck.
        """
        if not company:
            return self.env['account.tax']
        taxes = self.env['account.tax'].sudo().search([
            ('type_tax_use', '=', 'purchase'),
            ('company_id', '=', company.id),
        ], order='id asc')
        for tax in taxes:
            if abs(self._tax_amount(tax) - 5.0) < 0.001:
                return tax
        return taxes[:1]

    @api.model
    def check_commission_vat(self, line):
        """R5 - the tax on a commission line must match the beneficiary's status.

        This one is **not** overridable: a tax fact is not a commercial
        decision. It can still be switched off from
        *Compliance > Settings*, which is how a tenant stages a VAT cleanup.
        """
        blockers = []
        if not self._gate('gate_commission_vat'):
            return self._result(True, blockers)
        beneficiary = self._opt(line, 'partner_id')
        registration = self.party_vat_registration(beneficiary)
        contract = self._opt(line, 'contract_id')
        company = self._opt(contract, 'company_id') or self.env.company
        expected = self._vat_tax_for_company(company) if registration == self.VAT_REGISTERED else self.env['account.tax']
        current = self._opt(line, 'tax_ids') or self.env['account.tax']

        if registration == self.VAT_INVALID_TRN:
            blockers.append(_(
                'The beneficiary has a tax registration number that is not a valid UAE TRN '
                '(15 digits, starting 1 or 3): %s'
            ) % (self._opt(beneficiary, 'vat') or ''))
        elif registration == self.VAT_UNREGISTERED_COMPANY:
            if current:
                blockers.append(_(
                    'The beneficiary is a company with no TRN on file, so VAT cannot be applied. '
                    'Remove the tax or record the TRN.'
                ))
        elif registration == self.VAT_NOT_APPLICABLE:
            if current:
                blockers.append(_(
                    'The beneficiary is an individual, so no VAT applies to this commission. '
                    'Remove the tax.'
                ))
        else:
            if not current:
                blockers.append(_('The beneficiary is VAT registered, so the 5%% tax must be applied.'))
            elif expected and not expected.exists():
                blockers.append(_('No 5%% purchase tax is configured for company %s.') % company.display_name)

        return self._result(not blockers, blockers, {
            'registration': registration,
            'expected_tax_ids': expected.ids,
        })

    # ------------------------------------------------------------------
    # Enforcement
    # ------------------------------------------------------------------
    @api.model
    def _user_role(self):
        """Which approval authority, if any, the current user holds.

        The three role groups are the named authorities. Anyone who holds the
        parent group - an administrator, for instance - may also override, and
        is recorded as such.
        """
        for group_name, role in (
            ('sgc_sales_compliance_gate.group_override_ceo', 'ceo'),
            ('sgc_sales_compliance_gate.group_override_gcfo', 'gcfo'),
            ('sgc_sales_compliance_gate.group_override_fm', 'fm'),
        ):
            if self.env.user.has_group(group_name):
                return role
        if self.env.user.has_group('sgc_sales_compliance_gate.group_commission_override'):
            return 'authorised'
        return False

    @api.model
    def can_override(self):
        """Only the FM, the GCFO, the CEO or an administrator may override."""
        return bool(self._user_role())

    @api.model
    def record_case(self, model, res_id, action, outcome, blockers=None, reason=None, context=None):
        """Write the audit row for a gate decision."""
        return self.env['sgc.compliance.case'].sudo().create({
            'model': model,
            'res_id': res_id,
            'action': action,
            'outcome': outcome,
            'blockers': '\n'.join(blockers or []),
            'reason': reason,
            'user_id': self.env.uid,
            'role': self._user_role() or False,
            'company_id': self.env.company.id,
        })

    @api.model
    def enforce(self, result, model, res_id, action, label):
        """Apply the current mode to a gate result.

        ``off``     - do nothing at all.
        ``shadow``  - record the would-be block and let the action through.
        ``enforce`` - raise, unless the caller already holds an override.
        """
        mode = self._mode()
        if result['ok'] or mode == self.MODE_OFF:
            return True

        blockers = result['blockers']
        if mode == self.MODE_SHADOW:
            self.record_case(model, res_id, action, 'shadow_blocked', blockers=blockers)
            return True

        if self.override_granted(model, res_id):
            return True

        raise UserError(_('%s is blocked:\n\n%s') % (label, '\n'.join('- ' + b for b in blockers)))

    # ------------------------------------------------------------------
    # Overrides
    # ------------------------------------------------------------------
    OVERRIDE_CONTEXT_KEY = 'sgc_compliance_override_case_id'

    @api.model
    def override_case(self):
        """The override case being consumed, if any."""
        case_id = self.env.context.get(self.OVERRIDE_CONTEXT_KEY)
        if not case_id:
            return self.env['sgc.compliance.case']
        return self.env['sgc.compliance.case'].browse(case_id).exists()

    @api.model
    def override_granted(self, model, res_id):
        """``True`` when a valid override for this exact record is in force."""
        case = self.override_case()
        if not case:
            return False
        return (
            case.outcome == 'overridden'
            and case.model == model
            and case.res_id == res_id
        )

    @api.model
    def require_or_override(self, result, model, res_id, action, label):
        """Handle a gate that is not met.

        Returns ``True`` when the action may proceed, ``False`` when the caller
        must return the override dialog to the user, and raises when nobody may
        override.
        """
        if result['ok']:
            return True
        mode = self._mode()
        if mode == self.MODE_OFF:
            return True
        if mode == self.MODE_SHADOW:
            self.record_case(model, res_id, action, 'shadow_blocked', blockers=result['blockers'])
            return True
        if self.override_granted(model, res_id):
            return True
        if self.can_override():
            return False
        raise UserError(_('%s is blocked:\n\n%s') % (label, '\n'.join('- ' + b for b in result['blockers'])))
