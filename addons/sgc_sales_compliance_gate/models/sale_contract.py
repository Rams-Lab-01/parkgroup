# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""R1 and R2 - the contract creation gate and the SPA issuance gate.

Both gates are spine-agnostic. The contract is checked on **create** and on the
**state transition** into an SPA state, which catches the transition whichever
method performs it.
"""

from odoo import _, api, fields, models

from odoo.addons.sgc_sales_compliance_gate.models.compliance_service import SgcComplianceService


class SaleContractCompliance(models.Model):
    _inherit = 'sale.contract'

    # ------------------------------------------------------------------
    # Display
    # ------------------------------------------------------------------
    sgc_compliance_blockers = fields.Text(
        string='Compliance Blockers',
        compute='_compute_sgc_contract_compliance',
    )
    sgc_compliance_clear = fields.Boolean(
        string='Compliance Clear',
        compute='_compute_sgc_contract_compliance',
    )
    sgc_compliance_grandfathered = fields.Boolean(
        string='Grandfathered',
        copy=False,
        help='Set on contracts imported before the compliance gates were introduced. '
             'They are exempt from the gates, and the exemption is audited.',
    )

    @api.depends('buyer_id', 'state', 'property_id')
    def _compute_sgc_contract_compliance(self):
        service = self.env['sgc.compliance.service']
        for contract in self:
            result = service.check_contract_creation(contract)
            contract.sgc_compliance_blockers = '\n'.join(result['blockers'])
            contract.sgc_compliance_clear = result['ok']

    # ------------------------------------------------------------------
    # R1 - contract creation
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        contracts = super().create(vals_list)
        contracts._sgc_check_contract_creation()
        return contracts

    def _sgc_check_contract_creation(self):
        """Apply the R1 gate to these contracts.

        Returns ``True`` when they may proceed, ``False`` when the caller must
        return the override dialog to the user, and raises when nobody may
        override.
        """
        if self.env.context.get('skip_compliance_gate'):
            return True
        service = self.env['sgc.compliance.service']
        if service._mode() == service.MODE_OFF:
            return True
        for contract in self:
            if contract.sgc_compliance_grandfathered:
                continue
            result = service.check_contract_creation(contract)
            proceed = service.require_or_override(
                result, contract._name, contract.id, 'create',
                _('Creating the sale contract %s') % contract.display_name,
            )
            if not proceed:
                return False
        return True

    # ------------------------------------------------------------------
    # R2 - SPA issuance
    # ------------------------------------------------------------------
    SPA_STATES = ('spa_issued', 'spa_signed', 'signed', 'certificate_issued', 'handover')

    def _sgc_check_spa(self):
        """The R2 gate. ``True`` to proceed, ``False`` to open the override."""
        service = self.env['sgc.compliance.service']
        if service._mode() == service.MODE_OFF:
            return True
        for contract in self:
            if contract.sgc_compliance_grandfathered:
                continue
            result = service.check_spa_issuance(contract)
            proceed = service.require_or_override(
                result, contract._name, contract.id, 'issue_spa',
                _('Issuing the SPA for %s') % contract.display_name,
            )
            if not proceed:
                return False
        return True

    def write(self, vals):
        """Block the state transition into an SPA state when the gate is not met."""
        if 'state' in vals and vals['state'] in self.SPA_STATES:
            for contract in self:
                if contract.state == vals['state']:
                    continue
                if not contract._sgc_check_spa():
                    return self._sgc_open_spa_override()
        return super().write(vals)

    def action_issue_spa(self):
        """Issue the SPA - blocked until KYC and screening are processed.

        The installed spine and the local rewrite both define this method; this
        override gates it and then delegates, so whichever is in play still
        does the work.
        """
        if not self._sgc_check_spa():
            return self._sgc_open_spa_override()
        parent = super(SaleContractCompliance, self)
        if hasattr(parent, 'action_issue_spa'):
            return parent.action_issue_spa()
        return True

    def action_sign_spa(self):
        """Sign the SPA - same gate as issuance."""
        if not self._sgc_check_spa():
            return self._sgc_open_spa_override()
        parent = super(SaleContractCompliance, self)
        if hasattr(parent, 'action_sign_spa'):
            return parent.action_sign_spa()
        return True

    def _sgc_open_spa_override(self):
        """Return the override dialog for these contracts."""
        contract = self[:1]
        service = self.env['sgc.compliance.service']
        result = service.check_spa_issuance(contract)
        return self.env['sgc.compliance.override.wizard'].open_for(
            contract._name,
            contract.id,
            'issue_spa',
            _('Issuing the SPA for %s') % contract.display_name,
            result['blockers'],
        )

    def _sgc_apply_override(self, case):
        """Carry out the SPA issuance after an override was granted."""
        parent = super(SaleContractCompliance, self)
        if hasattr(parent, 'action_issue_spa'):
            return parent.action_issue_spa()
        return True

    # ------------------------------------------------------------------
    # Commission eligibility (owner rule, 7 Dec 2026)
    # ------------------------------------------------------------------
    SGC_SPA_OR_LATER = ('spa_signed', 'certificate_issued', 'in_progress', 'handover')

    @api.depends('state', 'collection_pct', 'commission_line_ids', 'installment_ids.state')
    def _compute_commission_eligibility(self):
        """Eligible once all three hold, with or without a payment schedule:
        the SPA is signed, the down payment (default 20%) is paid or an override
        was approved on one of its commission lines, and the required fees are
        paid (see _sgc_commission_fee_gaps)."""
        service = self.env['sgc.compliance.service']
        threshold = service.contract_collection_threshold()
        Case = self.env['sgc.compliance.case'].sudo()
        for contract in self:
            missing = []
            if not (contract.state in self.SGC_SPA_OR_LATER or service.contract_is_spa_signed(contract)):
                missing.append(_('the SPA is not signed'))
            pct = contract.collection_pct or 0.0
            if pct < threshold and not (contract.commission_line_ids and Case.search_count([
                    ('model', '=', 'property.commission.line'),
                    ('res_id', 'in', contract.commission_line_ids.ids),
                    ('outcome', '=', 'overridden')])):
                missing.append(_('only %.1f%% of the price is paid (%.0f%% down payment or an approved override needed)')
                               % (pct, threshold))
            missing += contract._sgc_commission_fee_gaps()
            contract.is_commission_eligible = not missing
            contract.commission_ineligible_reason = (
                _('Commission is not eligible yet: %s.') % '; '.join(missing)) if missing else False

    # fee group -> keywords in the fee invoice reference (same keywords as FEE_REF_KEYWORDS)
    SGC_COMMISSION_FEES = (
        ('Admin fee', ('admin fee',)),
        ('DLD / Registration fee', ('dld', 'registration fee', 'rak fee')),
        ('Oqood', ('oqood',)),
    )

    def _sgc_commission_fee_gaps(self):
        """Admin fee and DLD-or-Registration fee are always required; Oqood only
        where the contract registers under Oqood (Dubai). Each required fee must
        be invoiced and its payment fully received; other fees (transfer, title deed...) do not count."""
        self.ensure_one()
        invoices = self._sgc_unit_invoices() if self.id else self.env['account.move']
        # the registration rule comes from a module this one does not depend on
        rule = self['offplan_reg_rule_id'] if 'offplan_reg_rule_id' in self._fields else False
        needs_oqood = ('oqood' in (rule.display_name or '').lower()) if rule else \
            bool(invoices.filtered(lambda m: 'oqood' in (m.ref or '').lower()))
        gaps = []
        for label, words in self.SGC_COMMISSION_FEES:
            if label == 'Oqood' and not needs_oqood:
                continue
            group = invoices.filtered(lambda m: any(w in (m.ref or '').lower() for w in words))
            if not group:
                gaps.append(_('no %s payment received (not invoiced yet)') % label)
            elif group.filtered(lambda m: m.payment_state not in ('paid', 'in_payment')):
                gaps.append(_('%s payment not fully received') % label)
        return gaps

    # ------------------------------------------------------------------
    # Grandfathering
    # ------------------------------------------------------------------
    def action_sgc_grandfather(self):
        """Exempt these contracts from the gates.

        Used for contracts that were imported before the gates existed. The
        exemption is audited, so the population of exempt contracts stays
        visible and justified.
        """
        for contract in self:
            contract.sgc_compliance_grandfathered = True
            contract.message_post(
                body=_('This contract was marked as grandfathered and is exempt from the compliance gates.'),
                message_type='notification',
            )
            self.env['sgc.compliance.service'].record_case(
                contract._name, contract.id, 'grandfather', 'allowed',
                reason=_('Imported before the compliance gates were introduced.'),
            )
        return True

    def action_sgc_ungrandfather(self):
        """Remove the exemption and put the contract back under the gates."""
        for contract in self:
            contract.sgc_compliance_grandfathered = False
            contract.message_post(
                body=_('The grandfathering exemption was removed; the compliance gates apply again.'),
                message_type='notification',
            )
            self.env['sgc.compliance.service'].record_case(
                contract._name, contract.id, 'ungrandfather', 'allowed',
                reason=_('The exemption was removed.'),
            )
        return True
