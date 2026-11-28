# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Shared fixtures for the compliance gate tests."""

from unittest.mock import patch

from odoo.tests.common import TransactionCase


class SgcComplianceCase(TransactionCase):
    """Base fixture: a project, a unit, a buyer, a contract and an agent."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.service = cls.env['sgc.compliance.service']
        # The fixtures live in the database's own company, so that the bank
        # journal and the tax group the records need already exist.
        cls.Company = cls.env.company
        cls.project = cls.env['property.project'].create({
            'name': 'SGC Test Tower',
            'company_id': cls.Company.id,
        })
        cls.unit = cls.env['property.details'].create({
            'name': 'SGC Test Unit 1204',
            'project_id': cls.project.id,
            'company_id': cls.Company.id,
        })
        cls.joint_unit = cls.env['property.details'].create({
            'name': 'SGC Test Unit 1205',
            'project_id': cls.project.id,
            'company_id': cls.Company.id,
        })
        cls.journal = cls.env['account.journal'].search([
            ('type', 'in', ('bank', 'cash')),
            ('company_id', '=', cls.Company.id),
        ], limit=1)
        cls.tax_group = cls.env['account.tax.group'].search([
            ('company_id', '=', cls.Company.id),
        ], limit=1)

    # ------------------------------------------------------------------
    # Switch baseline
    # ------------------------------------------------------------------
    def setUp(self):
        """Put the gates on a known baseline before every test.

        The switches are tenant configuration: they live in
        ``ir.config_parameter`` and the suite runs against a live tenant, so
        a test that assumes "the KYC gate is on" would otherwise inherit
        whatever the operator last left the tenant at, and would fail on a
        tenant where the gate had been softened. A test must not depend on
        the ambient configuration of the database it runs in.

        The baseline is "every gate on, nothing enforced". The per-test
        transaction is rolled back afterwards and Odoo resets the registry
        cache, so the tenant's own values are back in place for the next
        test.
        """
        super().setUp()
        for name in self.service.GATE_DEFAULTS:
            self.service._set_gate(name, True)
        self.service._set_mode('off')

    # ------------------------------------------------------------------
    # Parties
    # ------------------------------------------------------------------
    def _make_partner(self, name='SGC Buyer', is_company=False, vat=None, city='Dubai'):
        return self.env['res.partner'].create({
            'name': name,
            'is_company': is_company,
            'city': city,
            'street': 'Test Street 1',
            'country_id': self.env.ref('base.ae').id if self.env.ref('base.ae', raise_if_not_found=False) else False,
            'vat': vat,
            'email': 'buyer@example.com',
            'phone': '+971500000000',
        })

    def _make_kyc(self, partner, state='approved'):
        """A KYC application for ``partner`` in the given state.

        ``kyc_management`` refuses any application that is not in ``draft``
        unless all four consents are given and an identity (Emirates ID or
        passport) is on file, so the fixture provides them. ``kyc_id`` is
        unique, so a counter is added when a partner files twice.
        """
        existing = self.env['kyc.application'].search_count([
            ('partner_id', '=', partner.id),
        ])
        return self.env['kyc.application'].create({
            'partner_id': partner.id,
            'company_id': self.Company.id,
            'kyc_id': 'KYC-TEST-%s-%s' % (partner.id, existing),
            'email': partner.email or 'buyer@example.com',
            'phone': partner.phone or '+971500000000',
            'first_name': (partner.name or 'Test')[:1],
            'last_name': (partner.name or 'Test')[1:] or 'Test',
            'state': state,
            'consent_terms_conditions': True,
            'consent_privacy_policy': True,
            'consent_data_processing': True,
            'consent_aml_kyc': True,
            'emirates_id': '784-1990-%012d-1' % (partner.id or 0),
        })

    def _make_screening(self, partner, state='cleared'):
        return self.env['aml.screening.result'].create({
            'name': 'SCR-TEST-%s-%s' % (partner.id or 0, state),
            'partner_id': partner.id,
            'screening_date': '2026-01-01 09:00:00',
            'screening_type': 'onboarding',
            'state': state,
            'company_id': self.Company.id,
        })

    def _make_risk(self, partner, state='approved', level='low'):
        return self.env['aml.risk.assessment'].create({
            'name': 'RSK-TEST-%s' % (partner.id or 0),
            'partner_id': partner.id,
            'assessment_date': '2026-01-01 09:00:00',
            'assessment_type': 'initial',
            'state': state,
            'final_risk_level': level,
            'computed_risk_level': level,
            'company_id': self.Company.id,
        })

    def _make_clear_buyer(self, name='SGC Clear Buyer'):
        """A buyer with KYC approved, screening cleared, risk approved."""
        buyer = self._make_partner(name=name)
        self._make_kyc(buyer, state='approved')
        self._make_screening(buyer, state='cleared')
        self._make_risk(buyer, state='approved')
        buyer.customer_rank = 1
        return buyer

    def _make_tax(self, name='SGC Test VAT 5%', amount=5.0):
        return self.env['account.tax'].create({
            'name': name,
            'amount': amount,
            'type_tax_use': 'purchase',
            'company_id': self.Company.id,
            'tax_group_id': self.tax_group.id if self.tax_group else False,
        })

    # ------------------------------------------------------------------
    # Contract
    # ------------------------------------------------------------------
    def _make_contract(self, buyer=None, unit=None, sale_price=100000.0, state='draft'):
        buyer = buyer or self._make_clear_buyer()
        unit = unit or self.unit
        return self.env['sale.contract'].create({
            'name': 'SGC/TEST/%s' % (self.env['ir.sequence'].next_by_code('sale.order') or 'X'),
            'property_id': unit.id,
            'buyer_id': buyer.id,
            'sale_price': sale_price,
            'company_id': self.Company.id,
            'state': state,
        })

    # ------------------------------------------------------------------
    # Mode
    # ------------------------------------------------------------------
    def _set_mode(self, mode):
        # Through the service, so that the stable-tier parameter cache is
        # cleared and the new mode takes effect immediately.
        self.service._set_mode(mode)

    def _reset_mode(self):
        self._set_mode('off')

    # ------------------------------------------------------------------
    # Override permission
    # ------------------------------------------------------------------
    def _as_privileged(self, privileged=True):
        """Force the override permission on or off for the duration of a block.

        The test user is an administrator, who may always override, so a test
        that checks the *refusal* has to take that permission away.
        """
        return patch.object(
            type(self.env['sgc.compliance.service']),
            'can_override',
            lambda service: privileged,
        )
