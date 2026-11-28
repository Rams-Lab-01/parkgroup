# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Post-install hooks.

* Seed the per-emirate registration rules (idempotent: only creates a missing
  emirate; a manager's edits are never overwritten).
* Backfill the existing sale contracts: resolve the emirate / off-plan flags,
  set a sensible status and flag the records that need review. Never invents
  certificate data.
"""
import logging

from odoo import fields

_logger = logging.getLogger(__name__)

# Ordered per-emirate seed. Values are the *seed only*; a manager may edit them
# afterwards and this hook will not touch an existing emirate row.
EMIRATE_RULES = [
    {
        'code': 'DU', 'sequence': 10,
        'local_reg_name': 'Oqood', 'local_certificate_name': 'Oqood Certificate',
        'authority_name': 'Dubai Land Department', 'system_name': 'Oqood Portal',
        'deadline_days': 90, 'fee_percentage': 4.0,
        'legal_reference': 'Law No. 13 of 2008', 'rule_verified': True,
    },
    {
        'code': 'AZ', 'sequence': 20,
        'local_reg_name': 'DARI',
        'local_certificate_name': 'Off-Plan Unit Sale Registration',
        'authority_name': 'ADREC', 'deadline_days': 0, 'fee_percentage': 0.0,
        'legal_reference': 'Law No. 3 of 2015', 'rule_verified': False,
    },
    {
        'code': 'SH', 'sequence': 30,
        'local_reg_name': 'SRERD', 'local_certificate_name': 'Preliminary Sale Contract',
        'authority_name': 'Sharjah Real Estate Registration Department',
        'system_name': 'SRERD Portal', 'deadline_days': 30, 'fee_percentage': 0.0,
        'legal_reference': 'Exec. Council Res. 34/2018', 'rule_verified': False,
    },
    {'code': 'AJ', 'sequence': 40, 'rule_verified': False},
    {'code': 'RK', 'sequence': 50, 'rule_verified': False},
    {'code': 'UQ', 'sequence': 60, 'rule_verified': False},
    {'code': 'FU', 'sequence': 70, 'rule_verified': False},
]


def _seed_rules(env):
    Rule = env['offplan.registration.rule']
    State = env['res.country.state']
    today = fields.Date.context_today(Rule)
    created = 0
    for seed in EMIRATE_RULES:
        values = dict(seed)
        code = values.pop('code')
        state = State.search(
            [('code', '=', code), ('country_id.code', '=', 'AE')], limit=1)
        if not state:
            _logger.warning('Off-plan registration: emirate code %s not found; skipped.', code)
            continue
        if Rule.search([('emirate_id', '=', state.id)], limit=1):
            continue  # already seeded or manager-edited: never overwrite
        values.setdefault('mandatory', True)
        values.setdefault('deadline_days', 0)
        values.setdefault('fee_percentage', 0.0)
        values['emirate_id'] = state.id
        if values.get('rule_verified'):
            values.setdefault('verified_on', today)
            values.setdefault('verified_by', env.user.id)
        Rule.create(values)
        created += 1
    _logger.info('Off-plan registration rules seeded: %s', created)


def post_init_hook(env):
    _seed_rules(env)

    contracts = env['sale.contract'].search([('property_id', '!=', False)])
    resolved = review = pending = 0
    for contract in contracts:
        # Force the stored computed fields to evaluate for existing rows.
        contract._compute_offplan_reg_is_offplan()
        contract._compute_offplan_reg_emirate_id()
        contract._compute_offplan_reg_rule_id()
        contract._compute_offplan_reg_required()
        contract._compute_offplan_reg_base_date()
        contract._compute_offplan_reg_deadline()
        contract._compute_offplan_reg_fee_amount()
        contract._compute_offplan_reg_needs_review()
        vals = {
            'offplan_reg_is_offplan': contract.offplan_reg_is_offplan,
            'offplan_reg_emirate_id': contract.offplan_reg_emirate_id.id or False,
            'offplan_reg_rule_id': contract.offplan_reg_rule_id.id or False,
            'offplan_reg_needs_review': contract.offplan_reg_needs_review,
        }
        if contract.offplan_reg_needs_review:
            review += 1
        else:
            resolved += 1
        # Only move a fresh/undecided status; never touch a workflow status.
        if contract.offplan_reg_status in ('pending', False):
            if contract.offplan_reg_required:
                vals['offplan_reg_status'] = 'pending'
                pending += 1
            else:
                vals['offplan_reg_status'] = 'not_required'
        contract.with_context(offplan_reg_syncing=True).write(vals)
    _logger.info(
        'Off-plan registration backfill: %s contracts (resolved=%s, needs_review=%s, pending=%s)',
        len(contracts), resolved, review, pending)
