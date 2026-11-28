# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""``sgc.contract.resolver`` - find the contract that governs a unit.

Used by the auto-fill (R4) to answer "which sale contract is this unit sold
under?". The answer drives every buyer field the payment and invoice forms
suggest.
"""

from odoo import _, api, fields, models


class SgcContractResolver(models.AbstractModel):
    _name = 'sgc.contract.resolver'
    _description = 'Resolves the sale contract governing a unit'

    # Most advanced first. A contract that has progressed further is the one
    # that governs the unit; a superseded draft is not.
    STATE_PRIORITY = (
        'certificate_issued',
        'handover',
        'in_progress',
        'spa_signed',
        'signed',
        'spa_issued',
        'confirmed',
        'confirmed_sale',
        'booked',
        'eoi',
        'draft',
    )

    @api.model
    def resolve_for_unit(self, unit):
        """The sale contract governing ``unit``, or an empty recordset."""
        Contract = self.env['sale.contract']
        if not unit:
            return Contract.browse()
        contracts = Contract.sudo().search([
            ('property_id', '=', unit.id),
            ('state', '!=', 'cancelled'),
        ], order='id desc')
        if not contracts:
            return Contract.browse()
        # Prefer the most advanced state; fall back to the newest record.
        for state in self.STATE_PRIORITY:
            for contract in contracts:
                if contract.state == state:
                    return contract
        return contracts[0]

    @api.model
    def resolve_for_partner(self, partner):
        """The sale contract of a customer, or an empty recordset.

        The customer is the buyer or the joint buyer of the contract, and any
        contact below the commercial entity counts as the same customer. When
        the customer holds more than one open contract the answer would be a
        guess, so nothing is returned and the record keeps the unit it has.
        """
        Contract = self.env['sale.contract']
        if not partner:
            return Contract.browse()
        commercial = partner.commercial_partner_id or partner
        partners = (commercial | commercial.child_ids | partner).ids
        contracts = Contract.sudo().search([
            ('property_id', '!=', False),
            ('state', 'not in', ('cancelled', 'refunded')),
            '|',
            ('buyer_id', 'in', partners),
            ('joint_buyer_id', 'in', partners),
        ], order='id desc')
        if len(contracts) != 1:
            # No contract, or more than one: do not guess.
            return Contract.browse()
        return contracts[0]

    @api.model
    def resolve_for_project_unit(self, project, unit):
        """Same as :meth:`resolve_for_unit`, but narrowed to a project.

        A unit always belongs to exactly one project, so the project is only
        used to reject a mismatched pair early.
        """
        contract = self.resolve_for_unit(unit)
        if not contract or not project:
            return contract
        contract_project = contract.property_id.project_id
        if contract_project and contract_project != project:
            return self.env['sale.contract'].browse()
        return contract
