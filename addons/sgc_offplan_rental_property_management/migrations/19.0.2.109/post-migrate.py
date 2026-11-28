# -*- coding: utf-8 -*-
"""19.0.2.109 — RAK Fee counts as a fee; recompute the totals.

The fee breakdown only knew DLD, admin, registration and Oqood charges, so a
RAK fee (4% of the sale price, charged by the Real Estate Regulatory
Authority) was counted as part of the price itself and pushed the unit over
its selling price.

This migration recomputes Total Paid and the fee split for every contract.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    _logger.info('19.0.2.109: recomputing total paid and fees on every sale contract')
    env = api.Environment(cr, SUPERUSER_ID, {})
    contracts = env['sale.contract'].sudo().search([])
    contracts._compute_total_paid()
    contracts._compute_total_paid_fees()
    env.cr.commit()
    _logger.info('19.0.2.109: recomputed %s contracts', len(contracts))
